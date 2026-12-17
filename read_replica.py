"""Run a HAC Groovy script on SAP Commerce's read-only database replica.

HAC runs every Groovy script inside a transaction (rolled back when commit is off). While that
transaction is open, the platform keeps the request thread on the primary database:
``Tenant.activateSlaveDataSource()`` has no effect there, and FlexibleSearch ignores the
``ctx.enable.fs.on.read-replica`` session attribute (``ReadOnlyConditionsHelper`` refuses the replica
whenever a transaction is running). A transaction belongs to its thread, so a new thread can switch.

``wrap_for_read_replica`` returns a Groovy script that:

1. starts a new thread, sets the tenant, opens a session there as HAC's user and language, and
   switches it to the replica (``flexiblesearch.readOnly.datasource``, else the first slave data source);
2. asks the database whether it is read only (SQL Server / Azure SQL:
   ``DATABASEPROPERTYEX(DB_NAME(), 'Updateability')``) and prints ``REPLICA=...``;
3. runs the original script, unchanged, with HAC's binding (``spring``, ``out``, ...) through a
   ``GroovyShell``, and returns its result.

Where the environment has a replica but the database does not answer ``READ_ONLY``, the script is not
run (``RESULT=ERROR``). Where it has none, the script runs on the primary database and says so
(``REPLICA_NOTE=``). The original script travels base64-encoded, so no quoting or ``${}`` in it can
break the wrapper.

Outside HAC's transaction nothing is rolled back, so this is for scripts that only read: combining it
with ``commit=True`` is refused.
"""
import base64

__all__ = ["wrap_for_read_replica", "WRAPPER_MARKER"]

WRAPPER_MARKER = "// hachack read-replica wrapper"

_WRAPPER = WRAPPER_MARKER + r""": the script below runs in a thread of its own on the read-only replica
/* groovylint-disable CatchException, CatchThrowable */
// Broad catches are deliberate: whatever fails is reported (RESULT=ERROR) and the data source switched back.
import de.hybris.platform.core.Registry
import de.hybris.platform.jalo.JaloSession
def srcText = new String(java.util.Base64.decoder.decode('@@SCRIPT_B64@@'), 'UTF-8')
def tenant = Registry.currentTenant
def ids = []
try { ids = tenant.allSlaveDataSourceIDs ?: [] } catch (Exception ignored) { }
def conf = spring.getBean('configurationService').configuration
def users = spring.getBean('userService')
def i18n = spring.getBean('commonI18NService')
def hacUser = users.currentUser
def hacLang = null
try { hacLang = i18n.currentLanguage } catch (Exception ignored) { }
def updateability = { ds ->
    def c = ds.connection
    try {
        def rs = c.createStatement().executeQuery("SELECT CAST(DATABASEPROPERTYEX(DB_NAME(), 'Updateability') AS varchar(20))")
        rs.next() ? rs.getString(1) : '?'
    } catch (Exception e) { "unknown (${e.class.simpleName})" } finally { c.close() }
}
def result = null
def scriptBinding = binding
def loader = this.class.classLoader
def worker = new Thread({
    try {
        Registry.setCurrentTenant(tenant)
        JaloSession.currentSession
        users.currentUser = hacUser
        if (hacLang) i18n.currentLanguage = hacLang
        boolean switched = false
        if (ids) {
            def rid = conf.getString('flexiblesearch.readOnly.datasource', 'readonly')
            tenant.activateSlaveDataSource(ids.contains(rid) ? rid : ids[0]); switched = true
        }
        try {
            def db = updateability(tenant.dataSource)
            println "REPLICA=${tenant.dataSource.ID} (replica=${tenant.isSlaveDataSource()}, database ${db}, replicas configured: ${ids ?: 'none'})"
            if (ids && !(tenant.isSlaveDataSource() && db == 'READ_ONLY')) {
                println 'RESULT=ERROR read-only replica not in use - the script was not run'
                result = 'ERROR'
                return
            }
            if (!ids) println 'REPLICA_NOTE=this environment has no read-only replica: the script ran on the primary database'
            result = new GroovyShell(loader, scriptBinding).evaluate(srcText, 'script.groovy')
        } finally {
            if (switched) tenant.deactivateAlternativeDataSource()
        }
    } catch (Throwable t) {
        result = 'ERROR'
        println "RESULT=ERROR ${t.class.name}: ${t.message}"
        t.stackTrace.take(12).each { println "  at ${it}" }
    } finally {
        try { JaloSession.currentSession.close() } catch (Throwable ignored) { }
        try { Registry.unsetCurrentTenant() } catch (Throwable ignored) { }
    }
} as Runnable, 'hachack-read-replica')
worker.start()
worker.join()
return result
"""


def wrap_for_read_replica(script: str) -> str:
    """Return a Groovy script that runs ``script`` on the read-only replica (see the module docstring)."""
    if not isinstance(script, str):
        raise TypeError("script must be a str")
    encoded = base64.b64encode(script.encode("utf-8")).decode("ascii")
    return _WRAPPER.replace("@@SCRIPT_B64@@", encoded)

import base64
import re
import shutil
import subprocess

import pytest

from read_replica import WRAPPER_MARKER, wrap_for_read_replica

SCRIPTS = [
    "println 'hello'",
    'def x = "a ${1 + 1} b"\nprintln "$x"\nreturn x',
    "println '''triple\n'quoted' \\\\ back\\slash'''",
    "// unicode: £ € ü — 日本   line separator\nprintln 'ok'",
    "@@SCRIPT_B64@@ is not a placeholder here",
    "",
]


def embedded(wrapped):
    m = re.search(r"decode\('([A-Za-z0-9+/=]*)'\)", wrapped)
    assert m, "no encoded script in the wrapper"
    return base64.b64decode(m.group(1)).decode("utf-8")


@pytest.mark.parametrize("script", SCRIPTS)
def test_script_travels_unchanged(script):
    assert embedded(wrap_for_read_replica(script)) == script


def test_wrapper_shape():
    wrapped = wrap_for_read_replica("println 1")
    assert wrapped.startswith(WRAPPER_MARKER)
    assert "@@SCRIPT_B64@@" not in wrapped
    assert "activateSlaveDataSource" in wrapped
    assert "deactivateAlternativeDataSource" in wrapped
    assert "new Thread(" in wrapped
    assert "GroovyShell(loader, scriptBinding)" in wrapped
    assert "READ_ONLY" in wrapped


def test_rejects_non_string():
    with pytest.raises(TypeError):
        wrap_for_read_replica(b"println 1")


GROOVY_PARSE = r"""
import org.codehaus.groovy.control.*
def text = new File(args[0]).getText('UTF-8')
def cu = new CompilationUnit()
cu.addSource('wrapper.groovy', text)
cu.compile(Phases.CONVERSION)   // parse and build the AST; class references are not resolved
println 'PARSED'
"""


@pytest.mark.skipif(shutil.which("groovy") is None, reason="groovy is not installed")
def test_wrapper_is_valid_groovy(tmp_path):
    wrapper = tmp_path / "wrapper.groovy"
    wrapper.write_text(wrap_for_read_replica(SCRIPTS[1]), encoding="utf-8")
    checker = tmp_path / "check.groovy"
    checker.write_text(GROOVY_PARSE, encoding="utf-8")
    out = subprocess.run(["groovy", str(checker), str(wrapper)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert "PARSED" in out.stdout

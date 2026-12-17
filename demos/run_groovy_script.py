import sys
import os

# Add the parent directory to Python path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from hac_client import HACClient

import argparse

parser = argparse.ArgumentParser(description="Run a Groovy script in HAC")
parser.add_argument("--replica", action="store_true",
                    help="run it on the read-only database replica (read-only scripts only)")
args = parser.parse_args()

# Define HAC instance details
HAC_URL = os.getenv("HAC_URL", "http://localhost:9002/hac")
USERNAME = os.getenv("HAC_USERNAME", "admin")
PASSWORD = os.getenv("HAC_PASSWORD", "nimda")

# Groovy script to execute (read only, so it can also run on the replica)
GROOVY_SCRIPT = """
import de.hybris.platform.servicelayer.search.FlexibleSearchQuery
def query = new FlexibleSearchQuery('SELECT {pk} FROM {Product}')
query.count = 1   // fetch one row; totalCount still counts them all
println "Products: ${spring.getBean('flexibleSearchService').search(query).totalCount}"
return "done"
"""

# Create HACClient instance with debug mode ON
hac = HACClient(HAC_URL, USERNAME, PASSWORD, debug=True)

# Login
if hac.login().get("success"):
    print("✅ Successfully logged in. Ready to execute commands.")
    
    # Execute Groovy script
    result = hac.execute_groovy_script(GROOVY_SCRIPT, replica=args.replica)

    # Display result
    if result:
        print("\n=== Execution Result ===")
        print(result.get("executionResult", "No result"))
        print("\n=== Output Text ===")
        print(result.get("outputText", "No output"))
        
        # If there's a stack trace, display it
        if result.get("stacktraceText"):
            print("\n=== Stack Trace ===")
            print(result["stacktraceText"])
else:
    print("❌ Failed to log in. Cannot execute HAC commands.")

# Turn off debug mode and try again
hac.set_debug(False)

import json
import subprocess
import sys

def test_cli_error(tmp_path):
    p=subprocess.run([sys.executable,"-m","vault","--root",str(tmp_path),"--tenant","t","--actor","a","get","missing"],capture_output=True,text=True)
    assert p.returncode==1 and not p.stdout
    err=json.loads(p.stderr); assert err["error"]=="DocumentNotFound" and err["message"]

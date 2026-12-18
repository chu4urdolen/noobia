#!/bin/sh
exec /usr/bin/python3 -c 'import json,os,sqlite3,urllib.request
try:
    response=urllib.request.urlopen("http://192.168.100.106:8080/health",timeout=2)
    online=response.status==200
except OSError:
    online=False
path=os.environ.get("LYNX_ACTION_LEDGER","/var/lib/lynx-agent/action_ledger.sqlite3")
calls={"read_it_with":"my_tool_calls","where":path,"readable":False}
if os.path.isfile(path):
    try:
        db=sqlite3.connect("file:"+path+"?mode=ro",uri=True,timeout=1)
        one=lambda q,*a: db.execute(q,a).fetchone()[0]
        calls.update(total=one("select count(*) from action_receipts"),cut_off=one("select count(*) from action_receipts where state=?","ambiguous"),held_events=one("select count(*) from held_events"),private=(os.stat(path).st_mode&0o077)==0,readable=True)
        db.close()
    except (OSError,sqlite3.Error) as exc:
        calls["error"]=str(exc)
print(json.dumps({"agent_installed":os.path.isfile("/usr/local/bin/lynx-agent"),"audit_log_present":os.path.isfile("/var/log/lynx-agent.jsonl"),"nexus_reachable":online,"my_tool_call_list":calls}))'

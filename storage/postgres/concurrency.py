"""Synthetic competing transactions in the harness-created isolated PostgreSQL database."""
import subprocess, sys, time

cid=sys.argv[1]
base=['docker','exec','-i',cid,'psql','-X','-v','ON_ERROR_STOP=1','-U','postgres','-d','dav_fixture','-Atq']
def query(sql):
    return subprocess.check_output(base,input=sql.encode(),timeout=15).decode().strip()
assert query("SELECT dav.mutate('a','cal','race','race','seed',NULL,false);") == '1029'
first=subprocess.Popen(base,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
second=None
try:
    first.stdin.write("BEGIN; SELECT dav.mutate('a','cal','race','race','winner',1029,false);\n")
    first.stdin.flush()
    assert first.stdout.readline().strip()=='1030'
    second=subprocess.Popen(base,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    second.stdin.write("SET application_name='dav-synthetic-competing-writer'; SELECT dav.mutate('a','cal','race','race','loser',1029,false);\n")
    second.stdin.flush()
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        if query("SELECT count(*) FROM pg_stat_activity WHERE application_name='dav-synthetic-competing-writer' AND wait_event_type='Lock';")=='1': break
        time.sleep(.1)
    else: raise AssertionError('competing session did not wait for database lock')
    first.stdin.write("COMMIT;\n\\q\n"); first.stdin.flush()
    assert first.wait(timeout=10)==0
    second.stdin.close()
    assert second.wait(timeout=10)!=0
    assert 'precondition' in second.stderr.read()
    assert query("SELECT encode(payload,'escape') FROM dav.resources WHERE account='a' AND collection='cal' AND href='race';")=='winner'
    assert query("SELECT count(*) FROM dav.changes WHERE account='a' AND collection='cal' AND href='race';")=='2'
finally:
    for proc in (first,second):
        if proc and proc.poll() is None:
            proc.kill(); proc.wait(timeout=5)
print('Competing transaction: observed lock wait and stale-write rejection')

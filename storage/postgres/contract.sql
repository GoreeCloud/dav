-- synthetic assertions; any failure stops psql
DO $$
DECLARE n bigint;
BEGIN
 PERFORM dav.create_collection('a','cal',0);
 PERFORM dav.create_collection('b','cal',1);
 IF dav.mutate('a','cal','a.ics','uid',decode('010d0aff','hex'),NULL,false)<>1 THEN RAISE EXCEPTION 'create'; END IF;
 IF (SELECT payload FROM dav.resources WHERE account='a' AND collection='cal')<>decode('010d0aff','hex') THEN RAISE EXCEPTION 'payload'; END IF;
 IF EXISTS(SELECT 1 FROM dav.resources WHERE account='b') THEN RAISE EXCEPTION 'scope'; END IF;
 BEGIN PERFORM dav.mutate('a','cal','a.ics','uid','stale',0,false); RAISE EXCEPTION 'accepted stale'; EXCEPTION WHEN SQLSTATE 'GC104' THEN NULL; END;
 BEGIN PERFORM dav.mutate('a','cal','b.ics','uid','duplicate',NULL,false); RAISE EXCEPTION 'accepted duplicate'; EXCEPTION WHEN SQLSTATE 'GC103' THEN NULL; END;
 BEGIN PERFORM dav.mutate('a','cal','../x','uid2','x',NULL,false); RAISE EXCEPTION 'accepted path'; EXCEPTION WHEN SQLSTATE 'GC101' THEN NULL; END;
 BEGIN PERFORM dav.mutate('a','cal','a.ics','uid','rollback',1,false); RAISE EXCEPTION USING ERRCODE='GC999', MESSAGE='injected failure'; EXCEPTION WHEN SQLSTATE 'GC999' THEN NULL; END;
 IF (SELECT seq FROM dav.collections WHERE account='a' AND name='cal')<>1 OR (SELECT count(*) FROM dav.delta('a','cal',42,0))<>1 THEN RAISE EXCEPTION 'rollback'; END IF;
 n:=dav.mutate('a','cal','a.ics','uid','update',1,false);
 IF n<>2 OR dav.mutate('a','cal','a.ics',NULL,NULL,n,true)<>3 THEN RAISE EXCEPTION 'delete'; END IF;
 IF NOT (SELECT deleted FROM dav.delta('a','cal',42,2)) THEN RAISE EXCEPTION 'tombstone'; END IF;
 IF dav.mutate('a','cal','a.ics','uid','recreate',NULL,false)<>4 THEN RAISE EXCEPTION 'recreate'; END IF;
 BEGIN PERFORM * FROM dav.delta('a','cal',43,0); RAISE EXCEPTION 'accepted epoch'; EXCEPTION WHEN SQLSTATE 'GC106' THEN NULL; END;
 FOR i IN 1..1024 LOOP n:=dav.mutate('a','cal','a.ics','uid','recreate',i+3,false); END LOOP;
 BEGIN PERFORM * FROM dav.delta('a','cal',42,3); RAISE EXCEPTION 'accepted expired'; EXCEPTION WHEN SQLSTATE 'GC107' THEN NULL; END;
 IF (SELECT count(*) FROM dav.delta('a','cal',42,4))<>1024 THEN RAISE EXCEPTION 'retention'; END IF;
 PERFORM dav.create_collection('a','quota',2);
 FOR i IN 1..16 LOOP PERFORM dav.mutate('a','quota','r'||i,'u'||i,decode(repeat('ab',1048576),'hex'),NULL,false); EXIT WHEN i=15; END LOOP;
 -- 15 MiB + existing calendar payload; another 1 MiB must fail.
 BEGIN PERFORM dav.mutate('a','quota','extra','extra',decode(repeat('ab',1048576),'hex'),NULL,false); RAISE EXCEPTION 'accepted quota'; EXCEPTION WHEN SQLSTATE 'GC105' THEN NULL; END;
 PERFORM dav.mutate('a','quota','r1',NULL,NULL,1,true);
 PERFORM dav.mutate('a','quota','extra','extra',decode(repeat('ab',1048576),'hex'),NULL,false);
END $$;
SELECT 'contract passed';

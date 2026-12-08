-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Synthetic fixture only; never apply to an existing database.
CREATE SCHEMA dav;
REVOKE ALL ON SCHEMA dav FROM PUBLIC;
CREATE TABLE dav.meta (singleton boolean PRIMARY KEY CHECK(singleton), epoch bigint NOT NULL CHECK(epoch>0));
INSERT INTO dav.meta VALUES (true,42);
CREATE TABLE dav.collections(account text NOT NULL, name text NOT NULL, kind integer NOT NULL CHECK(kind BETWEEN 0 AND 2), seq bigint NOT NULL DEFAULT 0 CHECK(seq>=0), PRIMARY KEY(account,name));
CREATE TABLE dav.resources(account text NOT NULL, collection text NOT NULL, href text NOT NULL, uid text NOT NULL, payload bytea NOT NULL CHECK(octet_length(payload) BETWEEN 1 AND 1048576), rev bigint NOT NULL CHECK(rev>0), PRIMARY KEY(account,collection,href), UNIQUE(account,collection,uid), FOREIGN KEY(account,collection) REFERENCES dav.collections(account,name));
CREATE TABLE dav.changes(account text NOT NULL, collection text NOT NULL, rev bigint NOT NULL, href text NOT NULL, deleted boolean NOT NULL, PRIMARY KEY(account,collection,rev), FOREIGN KEY(account,collection) REFERENCES dav.collections(account,name));
CREATE FUNCTION dav.valid_id(s text) RETURNS boolean LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $$ SELECT s COLLATE "C" ~ '^[a-zA-Z0-9_.-]{1,128}$' AND s NOT IN ('.','..') $$;
CREATE FUNCTION dav.create_collection(a text,c text,k integer) RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF NOT coalesce(dav.valid_id(a) AND dav.valid_id(c) AND k BETWEEN 0 AND 2,false) THEN RAISE EXCEPTION USING ERRCODE='GC101', MESSAGE='invalid collection'; END IF;
 PERFORM 1 FROM dav.meta WHERE singleton FOR UPDATE;
 IF EXISTS(SELECT 1 FROM dav.collections WHERE account=a AND name=c) THEN RAISE EXCEPTION USING ERRCODE='GC103', MESSAGE='conflict'; END IF;
 IF (SELECT count(*) FROM dav.collections)>=32 THEN RAISE EXCEPTION USING ERRCODE='GC105', MESSAGE='quota'; END IF;
 INSERT INTO dav.collections(account,name,kind) VALUES(a,c,k);
END $$;
CREATE FUNCTION dav.mutate(a text,c text,h text,u text,p bytea,expected bigint,remove boolean) RETURNS bigint LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE old dav.resources%ROWTYPE; n bigint; found_resource boolean;
BEGIN
 IF NOT coalesce(dav.valid_id(a) AND dav.valid_id(c) AND dav.valid_id(h) AND remove IS NOT NULL,false) THEN RAISE EXCEPTION USING ERRCODE='GC101', MESSAGE='invalid id'; END IF;
 IF NOT remove AND NOT coalesce(octet_length(u) BETWEEN 1 AND 512 AND u COLLATE "C" !~ '[[:cntrl:]]' AND octet_length(p) BETWEEN 1 AND 1048576,false) THEN RAISE EXCEPTION USING ERRCODE='GC101', MESSAGE='invalid resource'; END IF;
 -- A single fixture-wide writer lock protects the aggregate quota.
 PERFORM 1 FROM dav.meta WHERE singleton FOR UPDATE;
 SELECT seq INTO n FROM dav.collections WHERE account=a AND name=c;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='GC102', MESSAGE='not found'; END IF;
 SELECT * INTO old FROM dav.resources WHERE account=a AND collection=c AND href=h;
 found_resource := FOUND;
 IF remove AND NOT found_resource THEN RAISE EXCEPTION USING ERRCODE='GC102', MESSAGE='not found'; END IF;
 IF (found_resource AND expected IS DISTINCT FROM old.rev) OR (NOT found_resource AND expected IS NOT NULL) OR (remove AND expected IS NULL) THEN RAISE EXCEPTION USING ERRCODE='GC104', MESSAGE='precondition'; END IF;
 IF NOT remove THEN
  IF (found_resource AND old.uid<>u) OR EXISTS(SELECT 1 FROM dav.resources WHERE account=a AND collection=c AND uid=u AND href<>h) THEN RAISE EXCEPTION USING ERRCODE='GC103', MESSAGE='conflict'; END IF;
  IF (NOT found_resource AND (SELECT count(*) FROM dav.resources WHERE account=a AND collection=c)>=256) OR (SELECT coalesce(sum(octet_length(payload)),0) FROM dav.resources)-coalesce(octet_length(old.payload),0)+octet_length(p)>16777216 THEN RAISE EXCEPTION USING ERRCODE='GC105', MESSAGE='quota'; END IF;
 END IF;
 n:=n+1;
 UPDATE dav.collections SET seq=n WHERE account=a AND name=c;
 INSERT INTO dav.changes VALUES(a,c,n,h,remove);
 IF remove THEN DELETE FROM dav.resources WHERE account=a AND collection=c AND href=h;
 ELSE INSERT INTO dav.resources VALUES(a,c,h,u,p,n) ON CONFLICT(account,collection,href) DO UPDATE SET payload=excluded.payload, rev=excluded.rev;
 END IF;
 DELETE FROM dav.changes WHERE account=a AND collection=c AND rev<=n-1024;
 RETURN n;
END $$;
CREATE FUNCTION dav.delta(a text,c text,e bigint,s bigint) RETURNS TABLE(rev bigint,href text,deleted boolean) LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE n bigint;
BEGIN
 -- Read sequence, epoch and journal in the same statement snapshot (STABLE function).
 SELECT x.seq INTO n FROM dav.collections x WHERE x.account=a AND x.name=c;
 IF n IS NULL THEN RAISE EXCEPTION USING ERRCODE='GC102', MESSAGE='not found'; END IF;
 IF e IS DISTINCT FROM (SELECT epoch FROM dav.meta WHERE singleton) OR s IS NULL OR s<0 OR s>n THEN RAISE EXCEPTION USING ERRCODE='GC106', MESSAGE='invalid cursor'; END IF;
 IF s<greatest(n-1024,0) THEN RAISE EXCEPTION USING ERRCODE='GC107', MESSAGE='expired cursor'; END IF;
 RETURN QUERY SELECT x.rev,x.href,x.deleted FROM dav.changes x WHERE x.account=a AND x.collection=c AND x.rev>s ORDER BY x.rev;
END $$ STABLE;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA dav FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA dav FROM PUBLIC;

DO $$ BEGIN
 IF (SELECT seq FROM dav.collections WHERE account='a' AND name='cal')<>1028 THEN RAISE EXCEPTION 'restart sequence'; END IF;
 IF (SELECT count(*) FROM dav.delta('a','cal',42,4))<>1024 THEN RAISE EXCEPTION 'restart journal'; END IF;
 IF (SELECT payload FROM dav.resources WHERE account='a' AND collection='cal')<>'recreate'::bytea THEN RAISE EXCEPTION 'restart payload'; END IF;
 IF (SELECT count(*) FROM dav.resources WHERE account='a' AND collection='quota')<>15 THEN RAISE EXCEPTION 'restart quota'; END IF;
END $$;
SELECT 'restart passed';

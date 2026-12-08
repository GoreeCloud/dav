CREATE TABLE metadata (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 epoch INTEGER NOT NULL CHECK(epoch>0)
) STRICT;
CREATE TABLE collections (
 account TEXT NOT NULL, name TEXT NOT NULL,
 kind INTEGER NOT NULL CHECK(kind BETWEEN 0 AND 2),
 seq INTEGER NOT NULL DEFAULT 0 CHECK(seq>=0),
 PRIMARY KEY(account,name)
) STRICT;
CREATE TABLE resources (
 account TEXT NOT NULL, collection TEXT NOT NULL, href TEXT NOT NULL,
 uid TEXT NOT NULL, payload BLOB NOT NULL CHECK(length(payload) BETWEEN 1 AND 1048576),
 rev INTEGER NOT NULL CHECK(rev>0),
 PRIMARY KEY(account,collection,href),
 UNIQUE(account,collection,uid),
 FOREIGN KEY(account,collection) REFERENCES collections(account,name)
) STRICT;
CREATE TABLE changes (
 account TEXT NOT NULL, collection TEXT NOT NULL, rev INTEGER NOT NULL CHECK(rev>0),
 href TEXT NOT NULL, deleted INTEGER NOT NULL CHECK(deleted IN (0,1)),
 PRIMARY KEY(account,collection,rev),
 FOREIGN KEY(account,collection) REFERENCES collections(account,name)
) STRICT;
PRAGMA application_id=1195590742;
PRAGMA user_version=1;

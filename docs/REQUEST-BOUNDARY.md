# Synthetic request-target boundary

The experimental resource route parser admits only the exact raw ASCII
/dav/ACCOUNT/COLLECTION/RESOURCE shape. It applies existing identifier bounds,
rejects dot traversal, encoded/decoded ambiguities, fragments, queries, extra
segments and mismatched accounts. No URL decoder, HTTP framework, production
DAV routing, ACL, authentication, ETag, XML, iCalendar or vCard parsing is
implemented. A future gateway must pass the original request-target before
normalization and independently bind verified identity, collection permissions,
resource method and storage operation. This is a deliberately restrictive
development profile, not a claim of standards compliance or client compatibility.

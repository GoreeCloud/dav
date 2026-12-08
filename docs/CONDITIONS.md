# Restricted synthetic mutation conditions

The core maps exactly one create-only If-None-Match wildcard or exact
resource-bound strong revision If-Match tag to existing atomic storage
conditions. Delete accepts only the exact match. Repeated fields, lists,
weak tags, unconditional changes and mismatched resource tags are refused.
This deliberately narrow development profile is not complete HTTP or DAV
conformance. Gateway must retain individual header instances, authenticate
identity, authorize collection/resource and enforce the condition atomically
at storage. Tags are not signatures or authentication proof.

## Recovery epoch

The restricted tag profile is now gc2 and includes the active Store epoch. Tag generation and parsing receive the same current Store, not a caller-selected epoch. Earlier gc1 tags and tags from another epoch refuse. A restored store must receive a new independently held nonzero epoch; this module does not prove recency or prevent epoch reuse. Parse and mutation must remain serialized against that same Store, under independent authenticated resource authorization. The raw internal Condition type is not a gateway credential.

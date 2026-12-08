# Restricted synthetic mutation conditions

The core maps exactly one create-only If-None-Match wildcard or exact
resource-bound strong revision If-Match tag to existing atomic storage
conditions. Delete accepts only the exact match. Repeated fields, lists,
weak tags, unconditional changes and mismatched resource tags are refused.
This deliberately narrow development profile is not complete HTTP or DAV
conformance. Gateway must retain individual header instances, authenticate
identity, authorize collection/resource and enforce the condition atomically
at storage. Tags are not signatures or authentication proof.

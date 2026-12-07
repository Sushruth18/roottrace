"""The executor: the only RootTrace code that may change the cluster.

One action type (rollback of a ShopLite Deployment in namespace shop), run with the
roottrace-executor identity, only with an HMAC approval token bound to the action hash,
and audited on every call. Spec and interfaces: docs/executor.md.
"""

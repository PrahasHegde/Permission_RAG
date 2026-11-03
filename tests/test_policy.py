import pytest

from prag.models import AccessControl, Classification as C, User


def user(uid="u1", tenant="acme", roles=("engineer",), clearance=C.INTERNAL):
    return User(uid, tenant, frozenset(roles), clearance)


def acl(tenant="acme", cls=C.INTERNAL, roles=("engineer",), users=()):
    return AccessControl(tenant, cls, frozenset(roles), frozenset(users))


from prag.policy import can_access  # noqa: E402


@pytest.mark.parametrize(
    "u, a, expected",
    [
        (user(), acl(), True),
        (user(tenant="globex"), acl(), False),                                     # cross-tenant
        (user(clearance=C.PUBLIC), acl(), False),                                  # insufficient clearance
        (user(roles=("hr",)), acl(), False),                                       # wrong role
        (user(roles=("hr",)), acl(roles=("*",)), True),                            # wildcard role
        (user(roles=("hr",), clearance=C.PUBLIC), acl(roles=("*",)), False),        # wildcard still needs clearance
        (user("alice", roles=("hr",), clearance=C.RESTRICTED),
         acl(cls=C.RESTRICTED, roles=("executive",), users=("alice",)), True),      # explicit user grant
        (user("alice", roles=("hr",), clearance=C.CONFIDENTIAL),
         acl(cls=C.RESTRICTED, roles=("executive",), users=("alice",)), False),     # grant doesn't bypass clearance
        (user("alice", tenant="globex", roles=("hr",), clearance=C.RESTRICTED),
         acl(cls=C.RESTRICTED, roles=("executive",), users=("alice",)), False),     # same user id, other tenant
    ],
)
def test_can_access(u, a, expected):
    assert can_access(u, a) is expected


@pytest.mark.parametrize("bad", ["Acme", "a b", "x$y", "", "../etc", "r__x\"}"])
def test_identifiers_are_validated(bad):
    with pytest.raises(ValueError):
        user(tenant=bad)


def test_user_cannot_hold_wildcard_role():
    with pytest.raises(ValueError):
        user(roles=("*",))


def test_acl_granting_nobody_is_rejected():
    with pytest.raises(ValueError):
        acl(roles=(), users=())


def test_unknown_classification_rejected():
    with pytest.raises(ValueError):
        C.parse("top-secret")

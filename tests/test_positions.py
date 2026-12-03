import pytest

from scout.positions import Group, group_from_code, group_from_key


@pytest.mark.parametrize("code,group", [
    (11, Group.GK),
    (32, Group.FB), (38, Group.FB), (51, Group.FB), (59, Group.FB), (62, Group.FB), (68, Group.FB),
    (33, Group.CB), (34, Group.CB), (35, Group.CB), (36, Group.CB), (37, Group.CB),
    (64, Group.DM), (65, Group.DM), (66, Group.DM),
    (73, Group.CM), (74, Group.CM), (75, Group.CM), (76, Group.CM), (77, Group.CM),
    (71, Group.W), (72, Group.W), (78, Group.W), (79, Group.W),
    (82, Group.W), (83, Group.W), (84, Group.W), (86, Group.W), (87, Group.W),
    (85, Group.AM),
    (103, Group.W), (107, Group.W),
    (104, Group.ST), (105, Group.ST), (106, Group.ST), (115, Group.ST),
    ("83", Group.W),
])
def test_group_from_code(code, group):
    assert group_from_code(code) is group


@pytest.mark.parametrize("bad", [None, "", "abc", 0, 2, 3, 30, 999])
def test_group_from_code_unknown(bad):
    assert group_from_code(bad) is None


def test_group_from_key():
    assert group_from_key("centerdefensivemidfielder") is Group.DM
    assert group_from_key("keeper_long") is Group.GK
    assert group_from_key("nonsense") is None

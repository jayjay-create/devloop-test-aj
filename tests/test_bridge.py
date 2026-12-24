from helper_contract import check_refusals

from haushalt.bridge import FakeBridge


def test_the_stand_in_refuses_what_the_helper_refuses():
    bridge = FakeBridge()
    check_refusals(bridge, bridge.add_list("eins"), bridge.add_list("zwei"))

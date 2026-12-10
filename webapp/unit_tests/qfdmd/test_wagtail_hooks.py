from sites_conformes.dashboard.wagtail_hooks import UserbarPageAPILinkItem
from wagtail import hooks


def test_userbar_has_no_link_to_the_wagtail_api_we_do_not_serve(rf):
    items = []

    for construct_userbar in hooks.get_hooks("construct_wagtail_userbar"):
        construct_userbar(rf.get("/"), items, None)

    assert not any(isinstance(item, UserbarPageAPILinkItem) for item in items)

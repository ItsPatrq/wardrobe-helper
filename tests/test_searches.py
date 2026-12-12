from wardrobe import jobs, limits
from wardrobe.models import Category, Inspiration, InspirationPiece, LookStatus


def test_searches_page_lists_running_searches_and_cancels_them(client):
    job = jobs.start("search (quick)", "Open-knit tank top", "/inspirations/1")
    job.stage = "searching shops"
    page = client.get("/searches").text
    assert "Open-knit tank top" in page and "searching shops" in page
    assert "1 running" in client.get("/").text  # shown in the header on every page
    client.post(f"/searches/{job.id}/cancel")
    assert job.cancelled
    jobs.finish(job)
    assert "cancelled" in client.get("/searches/list").text
    assert client.get(f"/searches/{job.id}/bar").headers.get("HX-Refresh") == "true"


def test_plan_limits_show_in_percent(client):
    windows = {"five_hour": {"utilization": 0.42, "resetsAt": 0},
               "seven_day": {"utilization": 0.07, "resetsAt": 0}}  # fmt: skip
    limits.record({"unifiedWindows": windows})
    page = client.get("/searches").text
    assert "42%" in page and "7%" in page
    start = {"five_hour": 0.40, "five_hour_resets": 0.0}
    assert round(limits.used_since(start)["five_hour"]) == 2


def test_cancelling_a_look_left_working_by_a_stopped_server(client, session):
    insp = Inspiration(photo="inspirations/x.jpg", status=LookStatus.SHOPPING)
    session.add(insp)
    session.commit()
    client.post(f"/inspirations/{insp.id}/cancel")
    session.refresh(insp)
    assert insp.status == LookStatus.IDLE and insp.status_detail.startswith("Cancelled")


def test_find_it_yourself_offers_names_and_shop_links(client, session):
    piece = InspirationPiece(name="Open-knit tank top", category=Category.TOP,
                             search_terms="crochet tank top | ażurowy tank top")  # fmt: skip
    insp = Inspiration(photo="inspirations/x.jpg", pieces=[piece])
    session.add(insp)
    session.commit()
    page = client.get(f"/inspirations/{insp.id}").text
    assert "Find it yourself" in page
    assert 'data-term="crochet tank top"' in page and 'data-term="ażurowy tank top"' in page
    assert "q=crochet+tank+top" in page  # links start with the first name
    assert "Google Images" in page and "Pinterest" in page

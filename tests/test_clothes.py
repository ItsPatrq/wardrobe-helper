"""Adding many clothes at once, from photos."""

import io

import pytest
from PIL import Image
from sqlmodel import select

from tests.helpers import FakeAI
from wardrobe import clothes, jobs
from wardrobe.ai import AIError
from wardrobe.clothes import NO_CLOTHING, SeenItem, SeenItems
from wardrobe.models import BodyProfile, Category, Item, ItemDraft
from wardrobe.storage import media_file

PAGE = {"accept": "text/html"}


def picture(shade: int) -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (60, 80), (shade, 40, 40)).save(data, "PNG")
    return data.getvalue()


def upload(client, data: bytes, **form):
    files = {"photo": ("a.png", data, "image/png")}
    return client.post("/wardrobe/import/photo", files=files, data=form)


def seen(photo: int, **values) -> SeenItem:
    known = {
        "photo": photo, "is_clothing": True, "several_items": False, "category": "top",
        "name": "Navy linen shirt", "subcategory": "shirt", "color": "navy", "pattern": "plain",
        "material": "linen", "season": "spring-summer", "formality": "casual", "brand": "",
    }  # fmt: skip
    return SeenItem(**known | values)


@pytest.fixture
def ai(monkeypatch, ai_on):
    fake = FakeAI(SeenItems(items=[seen(n) for n in range(1, 5)]))
    monkeypatch.setattr("wardrobe.ai.get_ai", lambda: fake)
    return fake


def test_a_mixed_batch_loses_only_the_bad_photo(client, session):
    assert upload(client, picture(1)).status_code == 200
    bad = upload(client, b"not a photo")
    assert (bad.status_code, bad.json()["problem"]) == (400, "Not a photo")
    heic = upload(client, b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40)
    assert "HEIC" in heic.json()["problem"]
    again = upload(client, picture(1))
    assert (again.status_code, again.json()["problem"]) == (409, "duplicate")
    assert upload(client, picture(1), anyway="true").status_code == 200
    assert len(session.exec(select(ItemDraft)).all()) == 2


def test_drafts_are_no_items_until_they_are_added(client, session):
    upload(client, picture(1))
    assert session.exec(select(Item)).all() == []
    assert "1 new item to check" in client.get("/wardrobe").text
    assert "1 new item to check" in client.get("/").text
    page = client.get("/wardrobe/import/check").text
    assert "Choose a kind and a name for each photo." in page and "Needs a kind and a name" in page


def test_the_ai_fills_in_and_the_owner_adds(client, session, ai):
    session.add(BodyProfile(id=1, size_general="S"))
    session.commit()
    for shade in range(5):
        clothes.add_photo(session, picture(shade))  # all of them before the AI starts
    client.post("/wardrobe/import/recognise")
    assert [len(call["images"]) for call in ai.calls] == [4, 1]
    job = jobs.all_jobs()[0]
    assert (job.title, job.stage) == ("Your clothes (5 photos)", "done")
    first, *others = clothes.drafts(session)
    assert (first.name, first.size, first.ready) == ("Navy linen shirt", "S", True)
    data = {"draft": [d.id for d in others]} | {f"name-{d.id}": d.name for d in others}
    data[f"name-{others[0].id}"] = "My blue shirt"
    added = client.post("/wardrobe/import/add", data=data, follow_redirects=False)
    assert added.headers["location"].startswith(
        "/?done=items&added="
    )  # no look yet: back to the first steps
    session.expire_all()
    items = session.exec(select(Item)).all()
    assert [i.name for i in items] == ["My blue shirt"] + ["Navy linen shirt"] * 3
    assert items[0].category == Category.TOP and media_file(items[0].photo).exists()
    assert clothes.count_drafts(session) == 1
    assert upload(client, picture(2)).status_code == 409  # it is an item now

    ids = ",".join(str(i.id) for i in items)
    assert "4 items added" in client.get(f"/wardrobe?added={ids}").text
    client.post("/wardrobe/import/undo", data={"ids": ids})
    session.expire_all()
    assert session.exec(select(Item)).all() == [] and clothes.count_drafts(session) == 5


def test_a_group_that_fails_is_left_for_the_owner(client, session, ai):
    answers = iter([None, AIError("overloaded"), None])

    def answer(_):
        if error := next(answers):
            raise error
        return SeenItems(items=[seen(n) for n in range(1, 5)])

    ai.answer = answer
    for shade in range(9):
        clothes.add_photo(session, picture(shade))  # all of them before the AI starts
    client.post("/wardrobe/import/recognise")
    described = [d.described for d in clothes.drafts(session)]
    assert sorted(described) == [False] * 4 + [True] * 5 and described[8]
    assert all(d.tried for d in clothes.drafts(session))
    assert jobs.all_jobs()[0].stage == "failed"
    page = client.get("/wardrobe/import/check").text
    assert "4 photos were not recognised" in page and "Try again" in page
    assert 'action="/wardrobe/import/recognise"' in client.get("/searches").text


def test_what_the_owner_typed_survives_a_late_answer(client, session, ai):
    upload(client, picture(1))
    draft = clothes.drafts(session)[0]

    def answer(_):  # the owner types while the AI looks
        data = {f"name-{draft.id}": "Grandpa's shirt", f"size-{draft.id}": "XL"}
        client.post("/wardrobe/import/save", data=data)
        return SeenItems(items=[seen(1)])

    ai.answer = answer
    client.post("/wardrobe/import/recognise")
    session.expire_all()
    draft = clothes.drafts(session)[0]
    assert (draft.name, draft.size, draft.color) == ("Grandpa's shirt", "XL", "navy")


def test_a_photo_without_clothing_is_not_ticked(client, session, ai):
    ai.answer = SeenItems(items=[seen(1, is_clothing=False)])
    upload(client, picture(1))
    client.post("/wardrobe/import/recognise")
    draft = clothes.drafts(session)[0]
    assert (draft.note, draft.name, draft.include) == (NO_CLOTHING, "", False)
    assert NO_CLOTHING in client.get("/wardrobe/import/check").text
    client.post(f"/wardrobe/import/{draft.id}/remove")
    assert clothes.count_drafts(session) == 0 and not media_file(draft.photo).exists()


def test_choosing_a_kind_fills_in_the_usual_size(client, session):
    session.add(BodyProfile(id=1, size_shoes_eu="41"))
    session.commit()
    upload(client, picture(1))
    draft = clothes.drafts(session)[0].id
    saved = client.post("/wardrobe/import/save", data={f"category-{draft}": "shoes"}).json()
    assert saved == {str(draft): {"size": "41"}}


def test_the_form_works_without_javascript(client, session):
    files = [("photos", (f"{n}.png", picture(n), "image/png")) for n in range(3)]
    files.append(("photos", ("notes.txt", b"hello", "text/plain")))
    page = client.post("/wardrobe/import", files=files).text
    assert "Check 3 new items" in page and "notes.txt: Not a photo" in page


def test_the_ai_starts_while_photos_still_arrive(client, session, ai):
    for shade in range(3):
        upload(client, picture(shade))
    assert not ai.calls
    assert "3 photos are waiting to be recognised" in client.get("/wardrobe/import/check").text
    upload(client, picture(3))
    assert len(ai.calls) == 1 and all(d.described for d in clothes.drafts(session))


def test_an_ai_that_failed_is_not_asked_again_by_every_photo(client, session, ai):
    ai.error = AIError("overloaded")
    for shade in range(12):
        upload(client, picture(shade))
    assert len(ai.calls) == 1
    client.post("/wardrobe/import/recognise")
    assert len(ai.calls) <= 4  # two in a row: it does not work (one more was under way)


def test_a_row_unticked_by_the_owner_stays_so(client, session, ai):
    for shade in range(4):
        upload(client, picture(shade))
    draft = clothes.drafts(session)[0]
    client.post("/wardrobe/import/save", data={f"tick-{draft.id}": ""})
    session.expire_all()
    assert draft.include is False
    client.post("/wardrobe/import/save", data={f"name-{draft.id}": "My shirt"})
    session.expire_all()
    assert draft.include is True


def test_rows_to_look_at_come_first(client, session, ai):
    ai.answer = SeenItems(items=[seen(1), seen(2, several_items=True), seen(3), seen(4)])
    for shade in range(4):
        upload(client, picture(shade))
    page = client.get("/wardrobe/import/check").text
    order = [page.index(f'id="draft-{d.id}"') for d in clothes.drafts(session)]
    assert order[1] == min(order) and "to look at" in page and "look right" in page


def test_a_row_still_waiting_on_the_page_is_not_added(client, session, ai):
    """The AI may answer between two looks of the page: nobody has checked that item."""
    for shade in range(4):
        upload(client, picture(shade))
    first, late, *_ = clothes.drafts(session)
    data = {"draft": [first.id, late.id], f"name-{first.id}": first.name, f"name-{late.id}": ""}
    client.post("/wardrobe/import/add", data=data)
    session.expire_all()
    assert len(session.exec(select(Item)).all()) == 1 and clothes.count_drafts(session) == 3


def test_a_row_the_ai_looks_at_cannot_be_ticked_yet(client, session, monkeypatch):
    clothes.add_photo(session, picture(1))
    url = "/wardrobe/import/check"
    assert "disabled aria-label" not in client.get(url).text
    monkeypatch.setattr(clothes, "running_job", lambda: jobs.Job(1, "clothes", "x", url))
    assert "disabled aria-label" in client.get(url).text

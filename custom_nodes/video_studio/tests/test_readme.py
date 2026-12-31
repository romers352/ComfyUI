"""The links and pictures of the README, the guide and the first page of the repository."""
import pathlib
import re

import pytest

PACK = pathlib.Path(__file__).resolve().parents[1]
FIRST_PAGE = PACK.parents[1] / "README.md"  # ComfyUI's own, without Video Studio, if only this folder was copied
PAGES = [PACK / "README.md", PACK / "docs" / "GUIDE.md", FIRST_PAGE]
REPOSITORY = "romers352/ComfyUI"


def read(path):
    return path.read_text(encoding="utf-8")


def headings(path):
    """The names GitHub gives to the headings of a page."""
    return {re.sub(r"[^\w\- ]", "", line.lstrip("# ").lower()).replace(" ", "-") for line in read(path).splitlines() if re.match("#+ ", line)}


@pytest.mark.parametrize("page", PAGES, ids=lambda page: f"{page.parent.name}/{page.name}")
def test_links_and_pictures_exist(page):
    links = re.findall(r"\]\(([^)\s]+)\)|(?:src|href)=\"([^\"]+)\"", read(page))
    local = [link for link in map("".join, links) if not re.match("https?:|mailto:", link)]
    if page == FIRST_PAGE:
        local = [link for link in local if link.startswith("custom_nodes/video_studio")]
    for link in local:
        name, _, heading = link.partition("#")
        target = (page.parent / name).resolve() if name else page
        assert target.exists(), link
        assert not heading or heading in headings(target), link


@pytest.mark.parametrize("page", PAGES[:2], ids=lambda page: page.name)
def test_pictures_have_a_description(page):
    for picture in re.findall("<img[^>]+>", read(page)):
        assert re.search(r'alt="[^"]{20,}"', picture), picture


def test_everything_leads_to_the_same_branch():
    """The Colab links once led to a branch without Video Studio, and the notebook would have fetched that one, too."""
    [branch] = re.findall(r'branch = \\"([\w./-]+)\\"', read(PACK / "Video_Studio_Colab.ipynb"))
    notebook = f"https://colab.research.google.com/github/{REPOSITORY}/blob/{branch}/custom_nodes/video_studio/Video_Studio_Colab.ipynb"
    for path in [*PAGES, PACK / "web" / "studio.js"]:
        links = re.findall(rf"https://colab\.research\.google\.com/github/{REPOSITORY}[^)\"\s]*", read(path))
        assert set(links) == {notebook} or (path == FIRST_PAGE and not links), path
    assert re.findall(r"git clone -b (\S+) https://github\.com/(\S+)\.git", read(PACK / "README.md")) == [(branch, REPOSITORY)]
    for path in [*PAGES, PACK / "Video_Studio_Colab.ipynb"]:
        for link in re.findall(rf"https://github\.com/{REPOSITORY}/(?:blob|tree|archive/refs/heads)/([^)\s\"]+)", read(path)):
            assert link.startswith((f"{branch}/", f"{branch}.zip")), link

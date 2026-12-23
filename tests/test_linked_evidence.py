import asyncio
import json
import time
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from backend.main import Validator, Snapshot, snapshot
from backend.network import Retriever
from backend.public_search import PublicSearch

ACTION = "https://www.naukri.com/cloudgateway-apply/apply-services/v0/apply/saveCompanyApply?file=123456789012"
JOB = "https://www.naukri.com/job-listings-engineer-example-123456789012"
ATS = "https://boards.greenhouse.io/example/jobs/1234"


@pytest.mark.parametrize("company,body,expected", [
    ("Example", "<button>Apply</button>", "Active"),
    ("Example", "<p>Application deadline: 2020-01-01</p>", "Expired"),
    ("Example", "<p>Application deadline: 2020-01-01</p><button>Apply</button>", "Unverified"),
    ("Other", "<button>Apply</button>", "Unverified"),
])
def test_linked_page(monkeypatch, company, body, expected):
    monkeypatch.setenv("FRESHCHECK_PUBLIC_SEARCH", "1")
    def search(request):
        text = f"Title: Engineer at Example\nURL: {JOB}\nApply here: {ATS}"
        return httpx.Response(200, json={"result":{"content":[{"type":"text","text":text}]}})
    async def check():
        v = Validator(Retriever(httpx.MockTransport(lambda r: None), AsyncMock()))
        v.discovery.public = PublicSearch(httpx.MockTransport(search))
        job = {"@type":"JobPosting", "title":"Engineer", "hiringOrganization":{"name":company}}
        async def fetch(url, trace, **kwargs):
            v.network.check_host(url)
            assert str(url) == ATS
            trace["final_url"] = ATS
            return 200, f'<script type="application/ld+json">{json.dumps(job)}</script>{body}'
        v.network.retrieve = fetch
        assert (await v.check(ACTION))["status"] == expected
    asyncio.run(check())


def test_local_snapshot():
    html = f'<link rel="canonical" href="{JOB}"><h1>Engineer</h1><button>Apply</button>'
    data = Snapshot(url=ACTION, html=html, saved=int(time.time()*1000))
    assert snapshot(data)["status"] == "Active"
    with pytest.raises(HTTPException):
        snapshot(data.model_copy(update={"html":html.replace("123456789012","123456789013")}))
    with pytest.raises(HTTPException):
        snapshot(data.model_copy(update={"saved":0}))

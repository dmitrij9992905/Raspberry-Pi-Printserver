import re
from html.parser import HTMLParser
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def test_every_static_event_handler_has_an_existing_unique_html_element():
    class IDs(HTMLParser):
        def __init__(self): super().__init__();self.ids=[]
        def handle_starttag(self,tag,attrs):
            value=dict(attrs).get('id')
            if value:self.ids.append(value)
    html=IDs();html.feed((ROOT/'web/static/index.html').read_text())
    assert len(html.ids)==len(set(html.ids))
    referenced=set(re.findall(r"\$\('([^']+)'\)",(ROOT/'web/static/app.js').read_text()))
    assert referenced <= set(html.ids), referenced-set(html.ids)

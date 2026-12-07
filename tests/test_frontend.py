from html.parser import HTMLParser
import pytest
from test_web import web


class IDs(HTMLParser):
    def __init__(self):super().__init__();self.ids=[];self.links=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if 'id' in attrs:self.ids.append(attrs['id'])
        if tag=='a':self.links.append(attrs.get('href'))


@pytest.mark.parametrize('path,form',[('/print','printForm'),('/scan','scanForm'),('/scans','files'),('/accounts','authForm')])
def test_public_pages_have_independent_content_and_common_navigation(web,path,form):
    app,_,_=web;client=app.test_client();response=client.get(path)
    assert response.status_code==200
    html=IDs();html.feed(response.get_data(as_text=True))
    assert len(html.ids)==len(set(html.ids)) and form in html.ids
    assert all(link in html.links for link in ['/print','/scan','/scans','/accounts','/admin/overview'])
    assert sum(id in html.ids for id in ['printForm','scanForm','files','authForm'])==1


@pytest.mark.parametrize('section',['overview','sessions','scans','update','security','system','ipp'])
def test_admin_pages_require_separate_login_and_render_sidebar_after_auth(web,section):
    app,client,headers=web
    locked=client.get('/admin/'+section).get_data(as_text=True)
    assert 'id="rootLoginForm"' in locked and 'class="admin-sidebar"' not in locked
    result=client.post('/api/admin/login',json={'password':'separate-root-password'},headers=headers)
    assert result.status_code==200
    response=client.get('/admin/'+section);assert response.status_code==200
    html=IDs();html.feed(response.get_data(as_text=True))
    assert len(html.ids)==len(set(html.ids))
    assert 'adminLogout' in html.ids and 'rootLoginForm' not in html.ids
    if section == 'scans':
        assert {'pdfBuilder', 'pdfDownload', 'pdfSave'} <= set(html.ids)
    assert all('/admin/'+name in html.links for name in ['overview','sessions','scans','update','security','system','ipp'])


@pytest.mark.parametrize('accept,language,label',[
    ('ru-RU,ru;q=0.9,en;q=0.8', 'ru', 'Сканы этого сеанса'),
    ('de-DE,de;q=0.9,ru;q=0.8', 'en', 'Scans from this session'),
    ('en-US,ru;q=0.9', 'en', 'Scans from this session'),
])
def test_scan_page_uses_primary_browser_language(web, accept, language, label):
    app, _, _ = web
    client = app.test_client()
    response = client.get('/scans', headers={'Accept-Language': accept})
    html = response.get_data(as_text=True)
    assert f'<html lang="{language}">' in html and label in html


def test_language_setting_overrides_browser(web):
    app, _, _ = web
    client = app.test_client()
    client.set_cookie('printserver_lang', 'ru')
    response = client.get('/scans', headers={'Accept-Language': 'en'})
    assert '<html lang="ru">' in response.get_data(as_text=True)

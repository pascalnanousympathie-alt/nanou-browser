"""Actual Chromium layout and MCP host bridge, using only synthetic fixtures."""
import base64
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

HTML = (Path(__file__).resolve().parents[1] / "browser_ui.html").read_text()
PARENT = """<!doctype html><meta name=viewport content='width=device-width, initial-scale=1'>
<style>body{margin:0}iframe{display:block;width:100%;height:95vh;border:0}</style>
<iframe id="view" sandbox="allow-scripts"></iframe>
<script>
window.calls=[];window.initCalls=0;window.failInitialize=0;window.failTabs=false;
window.addEventListener('message',e=>{
 const view=document.getElementById('view');
 if(e.source!==view.contentWindow||e.data?.jsonrpc!=='2.0')return;
 const m=e.data;if(!m.id)return;
 const post=result=>e.source.postMessage({jsonrpc:'2.0',id:m.id,result},'*');
 if(m.method==='ui/initialize'){
   window.initCalls++;
   if(window.failInitialize){
     window.failInitialize--;
     e.source.postMessage({jsonrpc:'2.0',id:m.id,error:{code:-32000,data:{status:503}}},'*');
     return;
   }
   post({hostCapabilities:{serverTools:{}}});
   e.source.postMessage({jsonrpc:'2.0',method:'ui/notifications/tool-input',params:{arguments:{session_id:'fixture-session'}}},'*');
   return;
 }
 const name=m.params.name;window.calls.push(name);
 if(window.denyScroll&&name==='browser_scroll'){
   e.source.postMessage({jsonrpc:'2.0',id:m.id,error:{code:-32000,data:{status:401}}},'*');
   return;
 }
 if(name==='browser_session_status'){
   const data={session_id:'fixture-session',url:'https://academy.example/',title:'Académie - fixture',closed:false};
   if(!m.params.arguments?.session_id)data.status='connected';
   post({structuredContent:data});
 }
 else if(name==='browser_tabs_list'){
   if(window.failTabs){e.source.postMessage({jsonrpc:'2.0',id:m.id,error:{code:-32601}},'*');return;}
   post({structuredContent:{session_id:'fixture-session',tabs:[{tab_id:'fixture-tab',active:true,url:'https://academy.example/',title:'Fixture QA'}]}});
 }
 else if(name==='browser_screenshot')post({content:[{type:'image',mimeType:'image/png',data:window.fixturePNG}]});
 else if(name==='browser_scroll')post({structuredContent:{session_id:'fixture-session',scrolled:true}});
 else post({structuredContent:{error:'Unexpected fixture request'}});
});
</script>"""

def test_browser_panel_layout_and_auto_attach():
    destination = Path(os.environ["PANEL_SCREENSHOTS"])
    destination.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        sample = browser.new_page(viewport={"width": 900, "height": 500})
        sample.set_content("""<body style="margin:0;font:26px system-ui;color:#192634;background:#f6f4ef">
        <header style="padding:24px;background:white">Académie numérique · Fixture QA</header>
        <section style="padding:45px"><h1>Apprendre, progresser, transmettre.</h1>
        <p>Exemple synthétique pour le contrôle visuel.</p><button>Mon espace</button></section></body>""")
        image = base64.b64encode(sample.screenshot(type="png")).decode()
        sample.close()
        for width, height in [(360, 800), (430, 900), (1024, 800)]:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.set_content(PARENT)
            page.evaluate("({html,png})=>{window.fixturePNG=png;document.getElementById('view').srcdoc=html;}", {"html": HTML, "png": image})
            frame = page.frame_locator("#view")
            # Preserve actionable bridge diagnostics rather than just the address.
            try:
                expect(frame.locator("#status")).to_have_text("Hôte connecté")
            except AssertionError as exc:
                raise AssertionError(f"panel bridge calls={page.evaluate('window.calls')}; status={frame.locator('#status').inner_text()}; notice={frame.locator('#notice').inner_text()}") from exc
            expect(frame.locator("#url")).to_have_value("https://academy.example/")
            expect(frame.locator("#shot")).to_be_visible()
            expect(frame.locator("#status")).to_have_text("Hôte connecté")
            assert not frame.locator("#advanced").evaluate("(el)=>el.open")
            assert frame.locator("#reconnect").is_hidden()
            assert not frame.locator("#sid").is_visible()
            assert frame.locator("body").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
            assert page.evaluate("window.calls") == ["browser_session_status", "browser_tabs_list", "browser_screenshot"]
            page.screenshot(path=str(destination / f"panel-{width}.png"))
            frame.locator("#scroll-down").click()
            expect(frame.locator("#status")).to_have_text("Hôte connecté")
            assert page.evaluate("window.calls") == ["browser_session_status","browser_tabs_list","browser_screenshot","browser_scroll","browser_tabs_list","browser_screenshot"]
            page.evaluate("window.denyScroll=true")
            frame.locator("#scroll-down").click()
            expect(frame.locator("#status")).to_have_text("Autorisation requise")
            expect(frame.locator("#shot")).to_be_hidden()
            expect(frame.locator("#go")).to_be_disabled()
            expect(frame.locator("#tabs-open")).to_be_disabled()
            expect(frame.locator("#resume")).to_be_enabled()
            frame.locator("#resume").click()
            expect(frame.locator("#shot")).to_be_visible()
            expect(frame.locator("#go")).to_be_enabled()
            assert page.evaluate("window.calls.slice(6)") == [
                "browser_scroll", "browser_session_status", "browser_tabs_list", "browser_screenshot"
            ]
            print(f"Chromium panel {width}x{height}: PASS")
            page.close()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_content(PARENT)
        page.evaluate("({html,png})=>{window.failInitialize=1;window.fixturePNG=png;document.getElementById('view').srcdoc=html;}", {"html": HTML, "png": image})
        frame = page.frame_locator("#view")
        expect(frame.locator("#shot")).to_be_visible()
        expect(frame.locator("#status")).to_have_text("Hôte connecté")
        assert frame.locator("#reconnect").is_hidden()
        assert page.evaluate("window.initCalls") == 2
        assert page.evaluate("window.calls") == ["browser_session_status","browser_tabs_list","browser_screenshot"]
        page.screenshot(path=str(destination / "panel-auto-reconnect-390.png"))
        print("Chromium panel automatic handshake recovery: PASS")
        page.close()

        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_content(PARENT)
        page.evaluate("({html,png})=>{window.failInitialize=2;window.fixturePNG=png;document.getElementById('view').srcdoc=html;}", {"html": HTML, "png": image})
        frame = page.frame_locator("#view")
        expect(frame.locator("#reconnect")).to_be_visible()
        expect(frame.locator("#status")).to_have_text("Connexion indisponible")
        assert page.evaluate("window.calls") == []
        assert page.evaluate("window.initCalls") == 2
        frame.locator("#reconnect").click()
        expect(frame.locator("#shot")).to_be_visible()
        expect(frame.locator("#status")).to_have_text("Hôte connecté")
        assert page.evaluate("window.initCalls") == 3
        assert page.evaluate("window.calls") == ["browser_session_status","browser_tabs_list","browser_screenshot"]
        page.screenshot(path=str(destination / "panel-reconnect-390.png"))
        print("Chromium panel handshake recovery: PASS")
        page.close()

        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_content(PARENT)
        page.evaluate("({html,png})=>{window.failTabs=true;window.fixturePNG=png;document.getElementById('view').srcdoc=html;}", {"html": HTML, "png": image})
        frame = page.frame_locator("#view")
        expect(frame.locator("#shot")).to_be_visible()
        expect(frame.locator("#capability-state")).to_be_visible()
        expect(frame.locator("#tabs-open")).to_be_disabled()
        expect(frame.locator("#url")).to_have_value("https://academy.example/")
        expect(frame.locator("#status")).to_have_text("Hôte connecté")
        assert page.evaluate("window.calls") == ["browser_session_status","browser_tabs_list","browser_session_status","browser_screenshot"]
        page.screenshot(path=str(destination / "panel-compatible-390.png"))
        page.evaluate("window.failTabs=false")
        frame.locator("#advanced summary").click()
        frame.locator("#tabs-list").click()
        expect(frame.locator("#capability-state")).to_be_hidden()
        expect(frame.locator("#tabs-open")).to_be_enabled()
        expect(frame.locator("#shot")).to_be_visible()
        print("Chromium panel explicit missing-tabs recovery: PASS")
        browser.close()

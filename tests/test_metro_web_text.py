"""metro_web.page_text: the readable text of an agency's page."""
from infra_tracker.sources import metro_web


def test_page_text_drops_forms_and_chrome():
    html = ("<html><body><nav><li>Home</li></nav><form><p>Search the site here</p></form>"
            "<h2>Line 2</h2><p>The corridor is 15.7 km long with 16 stations.</p>"
            + "".join(f"<p>Paragraph {i} about the corridor and its stations, as the agency writes it.</p>" for i in range(6))
            + "<footer><p>Copyright</p></footer>"
            "</body></html>")
    t = metro_web.page_text(html)
    assert "15.7 km" in t and "Search the site" not in t and "Copyright" not in t


def test_page_text_reads_an_aspnet_page_wrapped_in_one_form():
    """punemetrorail.org wraps its whole body in <form runat=server>: with forms dropped nothing is left, so the page
    is read with them kept."""
    body = "".join(f"<li>Station {i}: a station of the corridor</li>" for i in range(8))
    html = ("<html><body><form id='form1'><h4>Vanaz to Chandni Chowk (Line 2A)</h4><ul>"
            "<li>The Metro Corridor for Vanaz–Chandani Chowk (1.12 Km &amp; 2 Stations)</li>" + body +
            "</ul></form></body></html>")
    t = metro_web.page_text(html)
    assert "(1.12 Km & 2 Stations)" in t and "Station 7" in t

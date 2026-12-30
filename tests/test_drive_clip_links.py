"""Links for the tunnel overlay. The signature below is also checked by
supabase/functions/_shared/clip_link_test.ts."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.drive_clip_links import clip_link, sign

ID = "1asLXod3vIC9anHl5spc3Tt801eQR71AL"


def test_signature_matches_edge_function():
    assert sign("test-key", ID, 1800000000) == "7dd1c24849acf43f6b673e234674d76c7d759001ecedb14e04f1afeb86ae151f"


def test_link_is_steady_within_a_day():
    day = 86400 * 20000
    assert clip_link("k", ID, day + 5) == clip_link("k", ID, day + 80000)
    assert f"exp={day + 2 * 86400}" in clip_link("k", ID, day + 5)

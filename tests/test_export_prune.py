"""The export-view prune: our own stale images go, everything else stays.

⚠ Why this exists: the pre-release review found "a temp file left in Windows Temp".
   `export_view` writes a fresh PNG into %TEMP%\\paracore_views on every call and nothing
   removed them, so the folder grew without limit. These tests pin the narrow predicate —
   OUR directory, OUR `view_` prefix, an image extension, past the cutoff.

⚠ The tests point `tools._VIEW_EXPORT_DIR` at a fixed scratch folder and clear only the
   files they planted, by name. No directory tree is ever removed.
"""
import contextlib
import os
import sys
import tempfile
import time

sys.path.insert(0, r"C:\Users\seyou\Paracore\paracore\mcp")

from mcp_core import tools

SCRATCH = os.path.join(tempfile.gettempdir(), "paracore_prune_test")
_PLANTED = ("view_old.png", "view_fresh.png", "other_old.png",
            "view_old.txt", "view_olddir")


def _clear_planted():
    """Remove only the files this module creates, each by explicit name."""
    for name in _PLANTED:
        path = os.path.join(SCRATCH, name)
        if os.path.isfile(path):
            os.remove(path)
        elif os.path.isdir(path):
            os.rmdir(path)          # only ever empty: the tests plant no file inside


def _plant(name, age_seconds, is_dir=False):
    path = os.path.join(SCRATCH, name)
    if is_dir:
        os.makedirs(path, exist_ok=True)
        return path
    with open(path, "w") as fh:
        fh.write("x")
    os.utime(path, (age_seconds, age_seconds))
    return path


@contextlib.contextmanager
def scratch_dir():
    """A fixture folder, with the module's constant redirected and restored."""
    saved = tools._VIEW_EXPORT_DIR
    os.makedirs(SCRATCH, exist_ok=True)
    _clear_planted()
    tools._VIEW_EXPORT_DIR = SCRATCH
    try:
        yield SCRATCH
    finally:
        tools._VIEW_EXPORT_DIR = saved
        _clear_planted()


OLD = time.time() - 30 * 86400
NOW = time.time()


class TestExportPrune:
    def test_removes_an_image_older_than_the_cutoff(self):
        with scratch_dir():
            _plant("view_old.png", OLD)
            assert tools._prune_old_exports() == 1
            assert not os.path.exists(os.path.join(SCRATCH, "view_old.png"))

    def test_keeps_a_recent_image(self):
        with scratch_dir():
            _plant("view_fresh.png", NOW)
            assert tools._prune_old_exports() == 0
            assert os.path.exists(os.path.join(SCRATCH, "view_fresh.png"))

    def test_keeps_a_file_this_tool_did_not_write(self):
        with scratch_dir():
            _plant("other_old.png", OLD)
            assert tools._prune_old_exports() == 0
            assert os.path.exists(os.path.join(SCRATCH, "other_old.png"))

    def test_keeps_a_non_image_with_our_prefix(self):
        with scratch_dir():
            _plant("view_old.txt", OLD)
            assert tools._prune_old_exports() == 0
            assert os.path.exists(os.path.join(SCRATCH, "view_old.txt"))

    def test_keeps_a_directory_even_with_our_prefix(self):
        with scratch_dir():
            _plant("view_olddir", OLD, is_dir=True)
            assert tools._prune_old_exports() == 0
            assert os.path.isdir(os.path.join(SCRATCH, "view_olddir"))

    def test_a_second_sweep_is_a_no_op(self):
        with scratch_dir():
            _plant("view_old.png", OLD)
            tools._prune_old_exports()
            assert tools._prune_old_exports() == 0

    def test_a_missing_directory_does_not_raise(self):
        saved = tools._VIEW_EXPORT_DIR
        tools._VIEW_EXPORT_DIR = os.path.join(SCRATCH, "no_such_dir_here")
        try:
            assert tools._prune_old_exports() == 0
        finally:
            tools._VIEW_EXPORT_DIR = saved

    def test_the_window_is_a_week(self):
        assert tools._VIEW_EXPORT_KEEP_DAYS == 7


class TestViewNameResolution:
    """A "Name (ViewType)" input must survive the round trip into ExportImage.

    ⚠ ExportImage takes a NAME, not the resolved View object, and resolves it AGAIN.
      Passing the bare `__v.Name` throws on exactly the duplicate-name case this input
      exists to disambiguate. Pin the canonical form so it cannot silently revert.
    """
    NAME = "02 - Ground Floor Plan (Floor Plan)"

    def _assert_canonical_call(self, snippet):
        call = [line for line in snippet.splitlines()
                if "var __shot = ExportImage(" in line]
        assert len(call) == 1, snippet
        assert '__v.Name + " (" + __v.ViewType + ")"' in call[0], call[0]
        assert ", __v.Name," not in call[0], call[0]   # bare name would re-resolve ambiguously

    def test_model_path_passes_the_canonical_name(self):
        self._assert_canonical_call(
            tools._export_view_snippet("C:/tmp/shot", self.NAME, 1200, True))

    def test_tags_path_passes_the_canonical_name(self):
        self._assert_canonical_call(
            tools._export_view_tags_snippet("C:/tmp/shot", self.NAME, 1200))

    def test_an_omitted_name_still_exports_the_active_view(self):
        snippet = tools._export_view_snippet("C:/tmp/shot", "", 1200, True)
        assert ", null," in snippet

    def test_resolver_prefers_the_full_name_and_refuses_an_ambiguous_bare_name(self):
        snippet = tools._view_resolve_snippet(self.NAME)
        assert '(c.Name + " (" + c.ViewType + ")")' in snippet
        assert "OrdinalIgnoreCase" in snippet
        assert "__m.Count > 1" in snippet

    def test_tags_path_counts_template_refusals(self):
        """⚠ Measured live: a template makes SetCategoryHidden THROW for every annotation
        category; it does not silently read back as visible. Counting only the read-back
        mismatch returned a clean image with dimensions still in it."""
        snippet = tools._export_view_tags_snippet("C:/tmp/shot", self.NAME, 1200)
        assert "__v.ViewTemplateId != null && __v.ViewTemplateId.Value != -1" in snippet
        assert "catch { if (__tpl) __locked++; }" in snippet

    def test_a_missing_name_lists_the_views_that_do_exist(self):
        """2026-12-15, live finding: the tool description promises the error lists the views
        that do exist, but the resolver threw a bare "no view named 'X'". The hint is now
        part of the resolver, and it must be DECLARED BEFORE the throw that calls it —
        Roslyn scripting hoists a local `Func` variable as null when a statement above its
        declaration line invokes it (measured: "Object reference not set…")."""
        snippet = tools._view_resolve_snippet("NOPE_VIEW")
        assert "__export_view_hint()" in snippet
        assert "Exportable views include:" in snippet
        assert "__shown.Count == 0" in snippet          # the empty-document branch
        decl = snippet.index("Func<string> __export_view_hint")
        first_call = snippet.index("__export_view_hint()")
        assert decl < first_call, "the hint must be declared before the throw that calls it"

    def test_a_view_template_name_is_named_as_a_template_not_missing(self):
        """A template's name is not a view name; saying "no view named 'L2 - Brick'" was the
        wrong diagnosis when the name exists as a template. Templates are still never offered
        in the hint list (the list filter keeps `!c.IsTemplate`)."""
        snippet = tools._view_resolve_snippet("L2 - Brick")
        assert "view TEMPLATE" in snippet
        assert "c.IsTemplate && c.Name.Equals(__vname" in snippet

    def test_the_hint_offers_sheets_only_when_there_are_no_other_views(self):
        """Measured on ForTesting.rvt: the first 24 alphabetical exportable views were ALL
        DrawingSheets, so {3D} (the default 3D view) was cut off by the cap. Sheets are
        filtered out of the suggestion list unless nothing else exists."""
        snippet = tools._export_view_hint_snippet()
        assert "ViewType.DrawingSheet" in snippet
        assert "__noSheets.Count > 0 ? __noSheets : new List<View>(__views)" in snippet
        assert "__active" in snippet and "__ordered.Insert(0, __active)" in snippet


class TestViewKindResolution:
    """The by-kind path added after the first live review. Its generated C# is emitted
    by Python f-strings, so a mis-escaped quote compiles in Python and silently produces
    a BROKEN error message (or an ExportImage call that ignores the resolved view)."""

    def test_the_kind_error_messages_keep_their_quotes(self):
        snippet = tools._view_resolve_snippet("", "3D")
        assert '"export_view: no view of kind \'" + __vkind + "\'.' in snippet
        assert '" views are of kind \'" + __vkind + "\': "' in snippet
        assert 'Select(c => "\'" + c.Name + "\'")' in snippet
        assert "no view of kind  + __vkind" not in snippet   # the mangled form

    def test_a_kind_resolution_passes_the_resolved_view_to_exportimage(self):
        """Without this, `view_kind="3D"` with no `view_name` passed `null` and
        ExportImage silently exported the ACTIVE view instead of the requested kind."""
        for snippet in (tools._export_view_snippet("C:/tmp/shot", "", 1200, True, "3D"),
                        tools._export_view_tags_snippet("C:/tmp/shot", "", 1200, "3D")):
            call = [line for line in snippet.splitlines() if "var __shot = ExportImage(" in line]
            assert len(call) == 1, snippet
            assert '__v.Name + " (" + __v.ViewType + ")"' in call[0], call[0]
            assert ", null," not in call[0], call[0]

    def test_no_kind_and_no_name_still_exports_the_active_view(self):
        for snippet in (tools._export_view_snippet("C:/tmp/shot", "", 1200, True),
                        tools._export_view_tags_snippet("C:/tmp/shot", "", 1200)):
            assert ", null," in snippet

    def test_a_name_narrows_the_views_of_a_kind(self):
        """The tool description says to pass view_name when a kind is ambiguous; the
        kind branch used to ignore view_name entirely, so that advice could not work."""
        snippet = tools._view_resolve_snippet("Level 1", "FloorPlan")
        assert "__vname.Length > 0" in snippet
        assert "__km = __kn" in snippet
        assert "c.Name.Equals(__vname, StringComparison.OrdinalIgnoreCase)" in snippet

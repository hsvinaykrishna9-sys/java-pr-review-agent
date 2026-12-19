from reviewer.diff import annotate_patch, parse_patch

PATCH = """@@ -1,4 +1,5 @@
 package demo;
+import java.util.List;
 
-public class Old {
+public class New {
 }
@@ -10,2 +11,3 @@ class X
 a
+b
 c
\\ No newline at end of file
"""


def test_parse_patch_tracks_new_side_lines():
    d = parse_patch(PATCH)
    assert d.added == {2, 4, 12}
    assert d.commentable == {1, 2, 3, 4, 5, 11, 12, 13}


def test_annotate_patch_numbers_only_new_lines():
    out = annotate_patch(PATCH).splitlines()
    assert out[2] == "    2|+import java.util.List;"
    assert out[4] == "     |-public class Old {"
    assert "    4|+public class New {" in out

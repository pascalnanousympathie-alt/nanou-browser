"""Read-only analysis for generated non-confidential text in the private workspace."""
import pytest
from private_workspace import PrivateWorkspace


@pytest.fixture
def workspace(monkeypatch):
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_ENABLED", "true")
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_STORAGE", "volatile")
    monkeypatch.delenv("NANOU_PRIVATE_WORKSPACE_DATABASE_URL", raising=False)
    monkeypatch.delenv("NANOU_PRIVATE_WORKSPACE_ENCRYPTION_KEY", raising=False)
    return PrivateWorkspace()


def call(workspace, name, **args):
    return workspace.invoke(name, args)


def put(workspace, path, value):
    result = call(workspace, "file_create", path=path, text=value)
    assert "error" not in result
    return result


def test_text_stats_unicode_and_empty_lines(workspace):
    meta = put(workspace, "example.txt", "Bonjour é\n\nSalut")
    assert call(workspace, "file_text_stats", path="example.txt") == {
        **meta, "characters": 16, "words": 3, "lines": 3, "blank_lines": 1}
    assert call(workspace, "file_info", path="example.txt") == meta


def test_diff_reports_versions_without_mutation(workspace):
    first = put(workspace, "a.txt", "A\nB\n")
    second = put(workspace, "b.txt", "A\nC\n")
    got = call(workspace, "file_diff", path="a.txt", other_path="b.txt")
    assert got["left"] == first and got["right"] == second
    assert not got["identical"] and not got["truncated"]
    assert "-B\n" in got["diff_lines"] and "+C\n" in got["diff_lines"]
    same = call(workspace, "file_diff", path="a.txt", other_path="a.txt")
    assert same["identical"] and same["diff_lines"] == []
    assert call(workspace, "file_info", path="b.txt") == second


def test_diff_bounded(workspace):
    put(workspace, "a.txt", "a" * 9000)
    put(workspace, "b.txt", "b" * 9000)
    got = call(workspace, "file_diff", path="a.txt", other_path="b.txt")
    assert got["truncated"] and sum(map(len, got["diff_lines"])) <= 8000
    put(workspace, "many.txt", "x\n" * 513)
    assert "error" in call(workspace, "file_diff", path="a.txt", other_path="many.txt")


@pytest.mark.parametrize("delimiter,value", [
    (",", 'a,b\n"two,parts",\n'),
    (";", 'a;b\n"two;parts";\n'),
    ("\t", 'a\tb\n"two\tparts"\t\n'),
])
def test_csv_profile_quoted_fields(workspace, delimiter, value):
    meta = put(workspace, "table.csv", value)
    assert call(workspace, "file_csv_profile", path="table.csv", delimiter=delimiter) == {
        **meta, "rows": 2, "cells": 4, "empty_cells": 1,
        "min_columns": 2, "max_columns": 2, "rectangular": True}


def test_csv_ragged_formula_and_no_cell_values(workspace):
    put(workspace, "table.csv", "a,b\n=SUM(1),2,3")
    got = call(workspace, "file_csv_profile", path="table.csv", delimiter=",")
    assert not got["rectangular"] and got["min_columns"] == 2 and got["max_columns"] == 3
    assert "SUM" not in str(got)


@pytest.mark.parametrize("value,delimiter", [('a,b\n"unterminated', ","), ("a\n", "|"),
                                               ("x\n" * 513, ","), (",".join(["x"] * 129), ",")])
def test_csv_limits_and_bad_input(workspace, value, delimiter):
    put(workspace, "table.csv", value)
    assert "error" in call(workspace, "file_csv_profile", path="table.csv", delimiter=delimiter)


def test_json_profile_counts_types_without_values(workspace):
    meta = put(workspace, "tree.json", '{"a":[1,true,null,"demo"],"b":{}}')
    got = call(workspace, "file_json_profile", path="tree.json")
    assert got == {**meta, "root_type": "object", "max_depth": 2, "nodes": 7,
                   "types": {"object": 2, "array": 1, "number": 1, "boolean": 1, "null": 1, "string": 1}}
    assert "demo" not in str(got)


@pytest.mark.parametrize("value", ['{"a":1,"a":2}', 'NaN', '1e9999', '[1,', '['*65+'0'+']'*65, '['*1500+'0'+']'*1500])
def test_json_invalid_or_excessive_nesting(workspace, value):
    put(workspace, "tree.json", value)
    assert "error" in call(workspace, "file_json_profile", path="tree.json")


def test_analysis_permissions_paths_and_types(workspace, monkeypatch):
    put(workspace, "a.txt", "plain")
    assert "error" in call(workspace, "file_csv_profile", path="a.txt", delimiter=",")
    assert "error" in call(workspace, "file_json_profile", path="a.txt")
    assert "error" in call(workspace, "file_diff", path="a.txt", other_path="../private.txt")
    assert "error" in call(workspace, "file_text_stats", path="missing.txt")
    assert "error" in call(workspace, "file_text_stats", path="a.txt", owner="other")
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_ENABLED", "false")
    assert "error" in call(workspace, "file_text_stats", path="a.txt")

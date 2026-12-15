"""Parallel 节点解析与作用域校验。"""

from __future__ import annotations

from autobranch.parser import parse
from autobranch.parser.models import DocumentSource, ParallelNode


def _doc(extra: str = "    max_concurrency: 2\n") -> DocumentSource:
    return DocumentSource(
        id="t",
        data=f"""tree: t
inputs: {{items: array}}
nodes:
  n1: {{type: Root, body: n2}}
  n2:
    type: Parallel
    variables: {{item: Param.items}}
    on_failure: continue
    collect:
      target: rows
      fields: [result]
{extra}    body: n3
  n3: {{type: Action, description: "处理 Param.item"}}
root: n1
""",
    )


def test_parallel_parses():
    result = parse(_doc(), None)
    assert result.checks.ok, result.checks.issues
    node = result.tree.root.children[0]
    assert isinstance(node, ParallelNode)
    assert node.variables == (("item", "Param.items"),)
    assert node.max_concurrency == 2
    assert node.collect_target == "rows"
    assert node.collect_fields == ("result",)


def test_parallel_invalid_options():
    result = parse(
        _doc("    max_concurrency: 0\n    collect: {target: '', fields: [bad-name]}\n"),
        None,
    )
    assert not result.checks.ok
    messages = " ".join(issue.message for issue in result.checks.issues)
    assert "max_concurrency" in messages
    assert "collect" in messages


def test_parallel_collect_target_is_known_after_node():
    result = parse(
        DocumentSource(
            id="t",
            data="""tree: t
nodes:
  n1: {type: Root, body: seq}
  seq: {type: Sequence, actions: [n2, n4]}
  n2:
    type: Parallel
    variables: {item: "[1,2]"}
    collect: {target: register_results, fields: [register_result]}
    body: n3
  n3:
    type: FunctionCall
    function: compute.add
    args: ["1", "2"]
    returns: {register_result: int}
  n4: {type: Action, description: "处理 Param.register_results"}
root: n1
""",
        ),
        None,
    )
    assert result.checks.ok, result.checks.issues


def test_parallel_body_local_output_known_inside_body_only():
    result = parse(
        DocumentSource(
            id="t",
            data="""tree: t
nodes:
  n1: {type: Root, body: seq}
  seq: {type: Sequence, actions: [n2, n4]}
  n2:
    type: Parallel
    variables: {item: "[1,2]"}
    body: body_seq
  body_seq: {type: Sequence, actions: [n3, n5]}
  n3:
    type: FunctionCall
    function: compute.add
    args: ["1", "2"]
    returns: {local_result: int}
  n5: {type: Action, description: "使用 Param.local_result"}
  n4: {type: Action, description: "使用 Param.local_result"}
root: n1
""",
        ),
        None,
    )
    messages = [issue.message for issue in result.checks.issues]
    assert any("Param.local_result" not in m and "local_result" in m for m in messages)
    # 只有 Parallel 之后的节点误报；body 内 n5 不应误报。
    locs = [issue.loc.path for issue in result.checks.issues if "local_result" in issue.message]
    assert locs == ["nodes/n4"]

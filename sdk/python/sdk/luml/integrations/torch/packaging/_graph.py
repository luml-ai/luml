"""Model preview from an independent, fixed-shape trace of the sample call."""

import operator

import torch
from torch import fx, nn
from torch.utils._pytree import tree_map_only


def _mark_leaf_output(module: nn.Module, args: tuple, result: object) -> object:
    # Preserve even calls such as Identity that would otherwise leave no trace.
    # This alias is inside the leaf, so it disappears when we group its operations.
    return tree_map_only(torch.Tensor, torch.ops.aten.alias.default, result)


class _Graph:
    def __init__(self, model: nn.Module) -> None:
        self.nodes: list[dict] = []
        self.edges: list[dict] = []
        self.modules: dict[str, str] = {}
        self.leaves: set[str] = set()
        self.ids: dict[str, int] = {}
        self.producers: dict[str, str] = {}
        self.calls: dict[str, str] = {}
        self.connected: set[tuple[str, str]] = set()
        # A shared layer can have several paths. Match the first one, as
        # named_parameters() does when producing the weights summary.
        paths = {layer: name for name, layer in model.named_modules()}
        self.canonical = {
            name: paths[layer]
            for name, layer in model.named_modules(remove_duplicate=False)
        }
        for layer, name in paths.items():
            self.modules[name] = type(layer).__name__
            if not list(layer.children()):
                self.leaves.add(name)
                layer.register_forward_hook(_mark_leaf_output)

    def add_node(self, name: str, kind: str, **fields: str) -> str:
        identifier = name
        while identifier in self.ids:
            self.ids[name] += 1
            identifier = f"{name}_{self.ids[name]}"
        self.ids[identifier] = 0
        self.nodes.append({"id": identifier, "type": kind, **fields})
        return identifier

    def connect(self, value: fx.Node, target: str) -> None:
        source = self.producers.get(value.name)
        # Exclude parameters/constants and edges internal to a leaf.
        if source is None or source == target or (value.name, target) in self.connected:
            return
        self.connected.add((value.name, target))
        edge: dict = {"from": source, "to": target}
        tensor = value.meta.get("val")
        if isinstance(tensor, torch.Tensor):
            edge["shape"] = list(tensor.shape)
        self.edges.append(edge)

    def add_operation(self, node: fx.Node) -> None:
        if node.target is operator.getitem:
            # Tuple/list unpacking selects a tensor from a multi-output operation.
            self.producers[node.name] = self.producers[node.all_input_nodes[0].name]
            return
        stack = node.meta["nn_module_stack"]
        call = next(reversed(stack))
        scope = self.canonical[stack[call][0]]
        if scope in self.leaves:
            # PyTorch distinguishes repeated calls in the stack key, while the
            # module path (and therefore the parameter names) stays the same.
            if call not in self.calls:
                kind = self.modules[scope]
                self.calls[call] = self.add_node(scope or kind, kind, module=scope)
            target = self.calls[call]
        else:
            name = getattr(node.target, "__name__", None)
            if not name:
                raise ValueError("unrecognized tensor operation")
            kind = name.split(".")[0]
            target = self.add_node(node.name, kind, scope=scope)
        self.producers[node.name] = target
        for value in node.all_input_nodes:
            self.connect(value, target)


def capture_graph(
    path: str, sample: dict[str, torch.Tensor], style: str, outputs: dict
) -> dict:
    model = torch.load(path, map_location="cpu", weights_only=False).eval()
    graph = _Graph(model)
    # Export before decomposition to keep operations like linear and matmul intact.
    program = torch.export.export(
        model,
        () if style == "mapping" else tuple(sample.values()),
        kwargs=sample if style == "mapping" else None,
        strict=False,
    )
    signature = program.graph_signature
    for value, name in zip(signature.user_inputs, sample, strict=True):
        graph.producers[value] = graph.add_node(name, "input")

    values = {node.name: node for node in program.graph.nodes}
    for node in values.values():
        if node.op == "call_function":
            graph.add_operation(node)
        elif node.op not in {"placeholder", "get_attr", "output"}:
            raise ValueError("unsupported operation in model graph")

    for value, name in zip(signature.user_outputs, outputs, strict=True):
        graph.connect(values[value], graph.add_node(name, "output"))
    return {"nodes": graph.nodes, "edges": graph.edges, "modules": graph.modules}

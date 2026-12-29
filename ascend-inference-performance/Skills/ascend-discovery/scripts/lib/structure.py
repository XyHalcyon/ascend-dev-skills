from intake import read
import ast,re
from collections import Counter,defaultdict
def understand(root):
    cfg=read(root/'config.json') if (root/'config.json').exists() else {}
    pipe=read(root/'model_index.json') if (root/'model_index.json').exists() else {}
    fields=cfg.get('text_config') or cfg
    switches=defaultdict(set);hooks=[];calls=Counter()
    for file in root.glob('*.sh'):
        for k,v in re.findall(r'"(\w+)"\s*:\s*(\d+)\b(?!\.)',file.read_text()):switches[k].add(int(v))
    for f in root.rglob('*.py'):
        try:tree=ast.parse(f.read_text())
        except (SyntaxError,UnicodeError):continue
        for node in ast.walk(tree):
            if isinstance(node,ast.FunctionDef) and 'step_profiler' in [a.arg for a in node.args.args+node.args.kwonlyargs]:
                hooks.append([str(f.relative_to(root)),node.name])
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):calls[node.func.attr]+=1
    return dict(architecture=pipe.get('_class_name') or fields.get('architectures') or fields.get('model_type') or cfg.get('_class_name'),
        components=[k for k,v in pipe.items() if isinstance(v,list) and any(v)],
        depth=fields.get('num_layers',fields.get('num_hidden_layers')),experts=fields.get('num_experts',fields.get('n_routed_experts')),
        switches={k:sorted(v) for k,v in switches.items()},hooks=hooks,calls=calls.most_common(30))

"""Inspect syntax without importing model packages. Produce candidate branches with provenance."""
import ast,re
from pathlib import Path
from scope import evidence,sha

def graph(root):
    defs=[];calls=[];guards=[];hooks=[];routes=[]
    for path in sorted(root.rglob('*.py')):
        if path.is_symlink() or path.stat().st_size>3000000:continue
        rel=str(path.relative_to(root))
        try:source=ast.parse(path.read_text())
        except (SyntaxError,UnicodeError):continue
        class Visitor(ast.NodeVisitor):
            stack=[]
            def visit_ClassDef(self,node):
                self.stack.append(node.name);self.generic_visit(node);self.stack.pop()
            def visit_FunctionDef(self,node):
                self.stack.append(node.name);name='.'.join(self.stack)
                defs.append([rel,node.lineno,name])
                if 'step_profiler' in [a.arg for a in node.args.args+node.args.kwonlyargs] and len(self.stack)==1:
                    hooks.append(dict(module='.'.join(path.relative_to(root).with_suffix('').parts),function=name,line=node.lineno))
                for dec in node.decorator_list:
                    if isinstance(dec,ast.Call) and isinstance(dec.func,ast.Attribute) and dec.func.attr in ('get','post','route') and dec.args and isinstance(dec.args[0],ast.Constant):
                        routes.append([rel,node.lineno,dec.func.attr,dec.args[0].value])
                self.generic_visit(node);self.stack.pop()
            visit_AsyncFunctionDef=visit_FunctionDef
            def visit_If(self,node):
                if self.stack:
                    symbols={x.id for x in ast.walk(node.test) if isinstance(x,ast.Name)}
                    symbols.update(x.attr for x in ast.walk(node.test) if isinstance(x,ast.Attribute))
                    guards.append(dict(source=rel,line=node.lineno,caller='.'.join(self.stack),symbols=sorted(symbols)))
                self.generic_visit(node)
            def visit_Call(self,node):
                if self.stack and isinstance(node.func,(ast.Name,ast.Attribute)):
                    calls.append([rel,node.lineno,'.'.join(self.stack),ast.unparse(node.func)[:120]])
                self.generic_visit(node)
        Visitor().visit(source)
    return dict(symbols=defs,calls=calls,branch_candidates=guards,hook_candidates=hooks,route_candidates=routes,
                provenance=evidence(root,{}),status='static candidates, require runtime evidence')

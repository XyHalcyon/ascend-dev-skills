from inventory_cli import inventory
def main(args):
    if args[0]=='discover':return inventory(args[1:])
    if args[0] in ('graph','understand'):
        from model_map import graph
        from pathlib import Path
        from structure import understand
        root=Path(args[1]).resolve()
        return graph(root) if args[0]=='graph' else dict(understand(root),graph=graph(root))
    if args[0]=='probe':
        from scope import probe
        return probe()
    raise ValueError('expected discover, probe or graph')


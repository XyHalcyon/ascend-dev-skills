"""Installed entry, private dependencies only."""
import sys,os,json
from pathlib import Path
sys.dont_write_bytecode=True
os.umask(0o077)
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'lib'))
def execute():
    data=json.loads((HERE/'skill.json').read_text())
    import contract
    contract.init(data['id'])
    args=sys.argv[1:]
    if not args or args[0] in ('--help','-h'):
        print(data['id'],data['title'],'\n',data['usage']+', reconcile-offline',', verify\n python3 scripts/run.py',data['example'])
        return
    if args[0]=='reconcile-offline':
        from reconcile_offline import main
        return main(args[1:])
    if args[0]=='verify':
        from bridge import audit
        v=audit(args[1])
        if v['producer']!=data['id']:raise ValueError('different producer')
        return v
    if args[0] not in data['usage'].split(', '):raise ValueError('unknown command for '+data['id'])
    import importlib
    return importlib.import_module(data['entry']).main(args)
if __name__=='__main__':
    try:
        result=execute()
        if result is not None:print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2))
    except (OSError,ValueError,KeyError,TypeError,IndexError) as error:
        print('ERROR:',error,file=sys.stderr);sys.exit(2)

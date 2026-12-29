import sys
from pathlib import Path
from integrity import require
from bridge import read
def dispatch(args,phase):
    if args[0]=='discover':
        from inventory_cli import inventory
        return inventory(args[1:])
    if args[0]=='collect':args=args[1:]
    require(args,'missing collection action')
    if args[0] in ('plan','run'):
        require(not any(x.split('=')[0] in ('--p','--ph','--pha','--phas','--phase') for x in args),'phase selected by installed skill')
        args=[*args,'--phase',phase]
    elif args[0] in ('inspect','status','summary','reconcile','audit'):
        require(read(Path(args[1])/'plan.json')['phase']==phase,'wrong phase')
        if args[0] in ('summary','reconcile','audit'):require(phase=='benchmark','benchmark command only')
    elif args[0] in ('supplement','window','recover'):require(phase=='profile','profile command only')
    else:require(args[0] in ('devices','--help','-h'),'unsupported collection action')
    import collect
    old=sys.argv
    try:
        sys.argv=[old[0],'collect',*args]
        collect.main()
    finally:sys.argv=old

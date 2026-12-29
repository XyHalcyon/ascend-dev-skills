from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import contract,kb_cli
if __name__=='__main__':
    contract.init('S9')
    if sys.argv[1:2]==['attest']:
        import attest
        try:attest.main(sys.argv[2:])
        except (ValueError,KeyError,TypeError,OSError) as e:sys.exit('attest: '+str(e))
    else:kb_cli.main()

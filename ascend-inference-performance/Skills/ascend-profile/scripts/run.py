import sys,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import core
def main():
    import contract
    contract.init('S3' if Path(__file__).with_name('trace.py').exists() else 'S5' if Path(__file__).with_name('lab.py').exists() else 'S4')
    capture=Path(__file__).with_name('capture')
    if capture.is_dir() and sys.argv[1:2]==['collect']:
        sys.path.insert(0,str(capture))
        import collection_cli
        return collection_cli.dispatch(sys.argv[1:],'profile')
    import metrics
    p=argparse.ArgumentParser();sp=p.add_subparsers(dest='act',required=True)
    cli={'focus':metrics.depth.focus,'columns':metrics.views.columns,'brief':metrics.views.brief,'pool':metrics.store,'pair':metrics.paired,'runs':metrics.runs}
    import lineage;lineage.register(sp,cli)
    import coverage_check;coverage_check.register(sp,cli)
    metrics.parser(sp)
    if Path(__file__).with_name('run_audit.py').exists():
        import run_audit
        run_audit.parser(sp);cli['check-run']=run_audit.audit
    import roofcalc
    roofcalc.parser(sp);cli['roofline']=roofcalc.run
    import methodlib
    sp.add_parser("guide").add_argument("book");cli["guide"]=methodlib.guide
    if Path(__file__).with_name('trace.py').exists():
        if capture.is_dir():sp.add_parser('collect',help='profile plan, inspect, run, audit or status')
        import topology,schedule
        schedule.parser(sp);cli.update(schedule=schedule.schedule,routing=schedule.routing)
        topology.parser(sp);cli.update(mesh=topology.mesh,activity=topology.activity)
        import profile_depth;profile_depth.register(sp,cli)
        import trace,discovery;discovery.parser(sp);cli.update(discover=discovery.survey)
        trace.parser(sp);cli.update(scan=trace.scan,measure=trace.measure,nest=trace.nest)
    if Path(__file__).with_name('lab.py').exists():
        import replay_trial
        replay_trial.parser(sp);cli['replay']=replay_trial.run
        import cohorts
        cohorts.parser(sp);cli.update(streams=cohorts.streams,paired=cohorts.paired)
        import lab,design;design.parser(sp);cli.update(design=design.catalogue)
        lab.parser(sp);cli.update(inspect=lab.summary,observe=lab.observe)
    if Path(__file__).with_name('review.py').exists():
        import review
        review.parser(sp);cli.update(show=review.show,lint=review.issue,issue=review.issue,publish=review.issue,verify=review.verify)
    a=p.parse_args();cli[a.act](a)
if __name__=='__main__':main()

import json,csv
def read(file):
    raw=file.read_text(encoding='utf-8-sig')
    if file.suffix.lower() in ('.yaml','.yml'):
        import yaml
        return yaml.safe_load(raw)
    if file.suffix=='.csv':return list(csv.DictReader(raw.splitlines()))
    return json.loads(raw)

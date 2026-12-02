"""Verify protected inputs and rebuild Sprint20 CSV/SVG in independent directories."""
import hashlib
import json
from pathlib import Path
import tempfile
from scripts.build_sprint20 import ROOT,build
from scripts.build_sprint20_figures import build as figures


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(root=ROOT):
    root=Path(root)
    baseline=json.loads((root/'config/sprint20_baseline.json').read_text())
    for group in ['archives','canonical','observations']:
        for path,checksum in baseline[group].items():
            if digest(root/path)!=checksum:
                raise ValueError('Protected baseline changed: '+path)
    for path,checksum in baseline['human_notes'].items():
        suffix=(root/path).read_bytes().partition(b'<!-- HUMAN NOTES -->')[2]
        if hashlib.sha256(suffix).hexdigest()!=checksum:
            raise ValueError('HUMAN NOTES changed: '+path)
    changed={}
    for group in ['notes','articles']:
        for name,checksum in baseline[group].items():
            path=root/name
            if not path.is_file():raise ValueError('Prior scientific text missing: '+name)
            if digest(path)!=checksum:
                archive=root/'data/wiki_updates/versions'/(checksum+'.md')
                if digest(archive)!=checksum:raise ValueError('Full previous archive missing: '+name)
                changed[name]=dict(before_sha256=checksum,after_sha256=digest(path),archive=str(archive.relative_to(root)))
    inputs={str(path.relative_to(root)):digest(path) for path in [root/'datasets/sprint20_note_audit.json',root/'datasets/sprint20_source_extracts.json',root/'datasets/sprint20_air_comparability.json']}
    with tempfile.TemporaryDirectory() as a,tempfile.TemporaryDirectory() as b:
        aa,bb=Path(a),Path(b)
        result=build(root,output=aa,require_local=True);build(root,output=bb,require_local=True)
        identical={}
        for path in aa.glob('*.csv'):
            if path.read_bytes()!=(bb/path.name).read_bytes() or path.read_bytes()!=(root/'datasets'/path.name).read_bytes():
                raise ValueError('CSV rebuild differs: '+path.name)
            identical['datasets/'+path.name]=digest(path)
        figures(root,output=aa);figures(root,output=bb)
        for path in aa.glob('*.svg'):
            if path.read_bytes()!=(bb/path.name).read_bytes() or path.read_bytes()!=(root/'docs/figures/sprint20'/path.name).read_bytes():
                raise ValueError('SVG rebuild differs: '+path.name)
            identical['docs/figures/sprint20/'+path.name]=digest(path)
    if inputs!={path:digest(root/path) for path in inputs}:
        raise ValueError('Hand-checked JSON inputs changed during rebuild')
    return dict(method='Two independent temporary directories plus worktree comparison; strict local original evidence. Hand-checked JSON inputs are preserved, not re-generated as scientific evidence.',
                result=result,byte_identical_outputs=identical,input_json_sha256=inputs,
                preserved=dict(baseline_archives=len(baseline['archives']),human_notes=len(baseline['human_notes']),
                               canonical=baseline['canonical'],observations=baseline['observations'],modified_text_full_versions=changed))

if __name__=='__main__':
    print(json.dumps(verify(),ensure_ascii=False,indent=2))

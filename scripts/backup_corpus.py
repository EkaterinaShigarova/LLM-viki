"""Create deterministic local corpus archives and verify every member; external export is separate."""
import argparse,gzip,hashlib,io,json,platform,tarfile
from pathlib import Path
import fitz
ROOT=Path(__file__).resolve().parents[1]

def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()

def verify(folder):
 folder=Path(folder);m=json.loads((folder/'manifest.json').read_text());found=set()
 for a in m['archives']:
  p=folder/a['name']
  if p.stat().st_size!=a['bytes'] or sha(p)!=a['sha256']:raise ValueError('Archive checksum mismatch: '+a['name'])
  with tarfile.open(p,'r:*') as archive:
   for member in archive:
    if not member.isfile() or member.name.startswith('/') or '..' in Path(member.name).parts or member.name in found:raise ValueError('Unsafe/duplicate member')
    found.add(member.name);r=m['files'][member.name];h=hashlib.sha256()
    with archive.extractfile(member) as f:
     for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    if member.size!=r['bytes'] or h.hexdigest()!=r['sha256']:raise ValueError('Member checksum mismatch: '+member.name)
 if found!=m['files'].keys():raise ValueError('Incomplete inventory')
 for source in m['sources']:
  entry=m['files'].get(source['relative_path'])
  if not entry or entry['sha256']!=source['sha256'] or entry['bytes']!=source['bytes'] or source['pages']<1:raise ValueError('Source inventory mismatch')
 if len({s['source_id'] for s in m['sources']})!=len(m['sources']):raise ValueError('Duplicate source identity')
 return dict(archives_verified=len(m['archives']),members_verified=len(found),pdfs=len(m['sources']),external_copy_verified=False,method='Read every archive and member, validate SHA256/bytes/path inventory. This is local integrity verification, not an external export or an actual restore.')

def build(root=ROOT,output=None):
 root=Path(root);out=Path(output or '/workspace/corpus-backup-sprint19');out.mkdir(parents=True,exist_ok=True)
 if (out/'manifest.json').exists():raise ValueError('Refusing to overwrite an existing backup; verify or choose another output directory')
 sources=json.loads((root/'config/sources.json').read_text())['sources'];files={};archives=[]
 def pack(name,paths):
  path=out/name
  with path.open('wb') as raw:
   stream=gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) if name.endswith('.gz') else raw
   with tarfile.open(fileobj=stream,mode='w',format=tarfile.PAX_FORMAT) as tar:
    for p in sorted(paths):
     rel=p.relative_to(root).as_posix();r=dict(sha256=sha(p),bytes=p.stat().st_size);files[rel]=r
     info=tarfile.TarInfo(rel);info.size=r['bytes'];info.mtime=0;info.mode=0o644;info.uid=info.gid=0;info.uname=info.gname=''
     with p.open('rb') as f:tar.addfile(info,f)
   if stream is not raw:stream.close()
  archives.append(dict(name=name,bytes=path.stat().st_size,sha256=sha(path)))
 for s in sorted(sources,key=lambda x:x['report_year']):
  p=root/'data/raw'/(s['sha256']+'.pdf')
  if sha(p)!=s['sha256'] or p.stat().st_size!=s['bytes']:raise ValueError('Original source mismatch')
  with fitz.open(p) as pdf:
   if len(pdf)!=s['pages']:raise ValueError('Page count mismatch')
  pack(f"original-{s['report_year']}.tar",[p])
 pack('processed.tar.gz',[p for p in (root/'data/processed').rglob('*') if p.is_file()])
 pack('article-versions.tar.gz',list((root/'data/wiki_updates/versions').glob('*.md')))
 pack('recovery-metadata.tar.gz',[root/p for p in ['config/sources.json','pyproject.toml','datasets/knowledge_notes.json','datasets/scientific_review.json','datasets/scientific_review_claims.json','docs/KARPATHY_ALIGNMENT.md']])
 m=dict(version=1,created_date='2026-12-03',timezone='Asia/Irkutsk',external_export_status='not_exported_local_preparation_only',sources=[dict(source_id=s['id'],sha256=s['sha256'],bytes=s['bytes'],pages=s['pages'],year=s['report_year'],relative_path='data/raw/'+s['sha256']+'.pdf') for s in sorted(sources,key=lambda x:x['report_year'])],files=files,archives=archives,tools=dict(python=platform.python_version(),pymupdf=fitz.VersionBind),structure='Paths relative to restored LLM-viki checkout; originals immutable; processed checkpoints and all existing local article versions included.')
 (out/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
 (out/'SHA256SUMS').write_text(''.join(f"{a['sha256']}  {a['name']}\n" for a in archives)+f"{sha(out/'manifest.json')}  manifest.json\n")
 return verify(out)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output');p.add_argument('--verify');a=p.parse_args();print(json.dumps(verify(a.verify) if a.verify else build(output=a.output),ensure_ascii=False,indent=2))

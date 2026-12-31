"""Build TaskProof UI from local assets and validated evidence. No API calls."""
import argparse
import base64
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from lab import service08, upstream, bounds09, fourpoint09, release10, guard10
from dataclasses import asdict
from lab.runtime import read

DS = ROOT / 'deepseek'
OUT = ROOT / 'web08'


def src(file):
    return (HERE / file).read_text('utf8').strip()


def js(value):
    """JSON is data. Escape tags and JS line breaks even for plain-text model outputs."""
    data = json.dumps(value, separators=(',', ':'), ensure_ascii=False)
    return (data.replace('&', r'\u0026').replace('<', r'\u003c').replace('>', r'\u003e')
            .replace('\u2028', r'\u2028').replace('\u2029', r'\u2029'))


def template(name):
    text = (src(name).replace('@@QUALIFY@@', src('release10.html')).replace('@@BOUNDS@@', src('bounds.html')).replace('@@SPRITE@@', src('sprite.svg')+'\n'+src('waves.svg'))
            .replace('@@THEME@@',src('glass-button.html')+'\n   @@THEME@@')
            .replace('@@BRAND@@', '<svg class="logo" aria-hidden="true"><use href="#mark"/></svg>')
            .replace('@@LAYERS@@', src('layers.svg'))
            .replace('@@THEME@@', '<button type="button" id="theme" class="icon-btn" aria-label="切换为浅色" data-tip="切换为浅色"><svg class="i sun" aria-hidden="true"><use href="#i-sun"/></svg><svg class="i moon" aria-hidden="true"><use href="#i-moon"/></svg></button>'))
    def lookup(m):
        key=m[1]
        if f'id="i-{key}"' not in src('sprite.svg'):
            raise ValueError('Unknown icon '+key)
        return f'<svg class="i" aria-hidden="true"><use href="#i-{key}"/></svg>'
    return re.sub(r'\{\{([\w-]+)\}\}',lookup,text)


def previews():
    out = {}
    for i,(key,spec) in enumerate(upstream.SPECS.items(), 1):
        item=read(DS / 'browser_replay' / f'{key}-1.json')['events'][0]['state']
        lines=item['source_code'].splitlines()
        line=next(j for j,s in enumerate(lines) if (spec['left']+spec['broken']+spec['right']).strip() in s)
        rows=[[j+1,s,'issue' if j==line else ''] for j,s in enumerate(lines)
              if line-1<=j<=line+1]
        fail=next(r for r in item['before']['cases'] if not r['ok'])
        out[key]=dict(index=i, title=item['title'], goal=item['goal'], rows=rows,
                      func=lines[0].split('def ')[1].split('(')[0], before=item['before']['passed'],
                      count=len(item['before']['cases']), fail=fail)
    return out


def boundary_lab():
    """Consumer of verified artifacts, not a second record of model generations."""
    four=fourpoint09.verify()
    folder=bounds09.OUT
    results=read(folder/'results.json')
    history=read(folder/'history.json')
    lookup={r['job']:r for group in history.values() for r in group}
    tasks={key:asdict(v) for key,v in bounds09.catalog().items()}
    examples=[]
    for name,tag in (('04-source-page','DeepSeek 原回答'),('03-page-cap-0','DeepSeek 所选选项展开'),
                     (None,'合成压力测试 · 非模型回答'),('06-pixel-tests-1','DeepSeek 原回答')):
        row=lookup[name] if name else next(r for r in results['missed_by_holdout']
                                   if r['task']=='shipping' and r['witness']['n']==50002)
        examples.append(dict(job=name,task=row['task'],expression=row['expression'],
                             caption=tag+(' · '+name if name else '')))
    return dict(results=results,four=four,tasks=tasks,examples=examples)


def assemble(kind):
    sheets='\n\n'.join(src(f+'.css') for f in ('kit','editor',kind,'glass'))
    script=src('core.js')+'\n\n'+src(kind+'.js')+'\n\n'+src('glass.js')
    if kind=='archive':
        sheets+='\n\n'+src('bounds.css')+'\n\n'+src('release10.css')
        script+='\n\n'+src('bounds.js')+'\n\n'+src('release10.js')
    page=template(kind+'.html')
    if kind=='studio':
        script=script.replace('@@PREVIEWS@@',js(previews()))
        return {OUT/'studio.css':sheets,OUT/'studio.js':script,OUT/'index.html':page,
                ROOT/'web/style.css':src('legacy.css')+'\n\n'+src('glass.css')+'\n\n'+src('condition10.css'),
                ROOT/'web/app.js':src('legacy.js').replace('/*@@CONDITION@@*/',src('condition10.js'))+'\n\n'+src('glass.js'),
                ROOT/'web/index.html':src('legacy.html').replace('@@INTAKE@@',src('condition10.html')).replace('@@GLASS@@',src('glass-button.html'))}
    if kind!='archive':
        raise ValueError(kind)
    records=service08.rows_view()
    overview=service08.overview()
    live=read(DS/'browser_live/live.json')['events'][-1]['state']
    pairs=read(DS/'recovery/rows.json')
    statuses={}
    for name in ('choice','condition','factors','functions','console'):
        for r in read(DS/(name+'.json')):
            statuses.setdefault(r['job'],r.get('status') or r['result']['status'])
    for task in read(DS/'tools.json'):
        for r in task['steps']:
            statuses[r['job']]='tool'
    for pair in pairs:
        for arm in ('blind','feedback'):
            statuses[pair[arm]['job']]=pair[arm]['result']['status']
    statuses['08-web-live']=live['status']
    if (len(records)!=len(statuses) or len(records)!=226 or
            {r['model'] for r in records}!={'deepseek-flash'} or live['status']!='passed'):
        raise ValueError('Evidence set mismatch')
    for r in records:
        r['status']=statuses[r['id']]
    step=live['steps'][0]
    example=dict(source=live['source_code'],before=live['before'],patch=step['proposal']['diff'],
                 result=step['result'], answer=step['answer'],meta=step['meta'])
    follow=[dict(id=p['id'],reason=p['reason'],blind=p['blind']['job'],
                 feedback=p['feedback']['job']) for p in pairs]
    summary=release10.verify()
    traces=read(release10.OUT/'trace.json')
    featured=(*release10.CASES, 'cap-01','zero','hole',*('08-feedback-'+key for key in release10.CASES[-2:]))
    originals={key:guard10.TASKS[traces[key]['task']]['sources'][traces[key]['case']] for key in featured}
    release=dict(summary=summary,trace={key:traces[key] for key in featured},originals=originals)
    bundle=dict(records=records,overview=overview,example=example,pairs=follow,bounds=boundary_lab(),release=release)
    pic=base64.b64encode((DS/'browser_live/live.jpg').read_bytes()).decode()
    page=(page.replace('@@STYLE@@',sheets).replace('@@SCREEN@@',pic)
          .replace('@@JS@@',script).replace('@@BUNDLE@@',js(bundle)))
    return {ROOT/'DeepSeek-演示.html':page}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only',choices=('studio','archive'))
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    for kind in ([args.only] if args.only else ['studio','archive']):
        for p,txt in assemble(kind).items():
            if re.search(r'@@[A-Z]+@@',txt): raise ValueError(f'Unresolved field in {p}')
            data=(txt+'\n').encode('utf8')
            if args.check:
                if not p.is_file() or p.read_bytes()!=data:
                    raise SystemExit(f'Generated asset out of date: {p}')
            elif not p.is_file() or p.read_bytes()!=data:
                p.write_bytes(data)
            print('check' if args.check else 'build',p.relative_to(ROOT),len(data))


if __name__=='__main__':
    main()

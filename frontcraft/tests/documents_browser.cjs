const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PW_LOCAL || 'playwright');
const folder = path.resolve(__dirname, '../artifacts/browser-check/latest');
fs.mkdirSync(folder, {recursive:true});

async function inspect(browser, layout, port) {
  const origin = `http://127.0.0.1:${port}`;
  const page = await browser.newPage({viewport:{width:1440,height:900}, locale:'zh-CN'});
  page.setDefaultTimeout(4000);
  const result = {requests:[], errors:[], widths:[]};
  let fixture = 'vite';
  page.on('response', r => {
    if (r.url().startsWith(origin+'/api/')) result.requests.push([fixture,r.status(),r.url()]);
  });
  page.on('pageerror', e => result.errors.push(e.message));
  page.on('console', m => {
    if (m.type()==='error') result.errors.push([m.text(),m.location().url]);
  });
  const actions = page.locator(layout==='B'?'.document-row':'.text-button');
  const names = page.locator('.document-name');
  const detail = page.locator('.detail-panel');
  const close = page.locator('.close-detail');
  const shot = name => page.screenshot({path:path.join(folder,`${layout}-${name}.png`),fullPage:true});
  const count = n => page.waitForFunction(n=>document.querySelectorAll('.document-name').length===n,n);
  const search = async (status,name,n) => {
    await page.locator('select').selectOption(status);
    await page.locator('input').fill(name);
    await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname==='/api/documents'),page.locator('.primary-button').click()]);
    await count(n);
  };
  const resize = async width => {
    await page.setViewportSize({width,height:width===390?844:900});
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
  };
  const focused = button => button.evaluate(el=>el===document.activeElement);
  const checkLayout = async (width, title, id) => {
    await resize(width);
    const drawer = layout==='A'||width<1024;
    const sample = {fixture,width,drawer};
    result.widths.push(sample);
    assert.equal(await detail.isVisible(),!drawer, `unexpected initial detail at ${width}`);
    sample.overflow=await page.evaluate(()=>Math.max(document.documentElement.scrollWidth-innerWidth,...Array.from(document.querySelectorAll('.table-scroll'),el=>el.scrollWidth-el.clientWidth)));
    assert.equal(sample.overflow,0);
    if (layout==='A') {
      const header=await page.locator('th:last-child').boundingBox();
      assert.equal(!!header,width>640);
      const cells=await page.locator('tbody tr').evaluateAll(rows=>rows.map(row=>{
        const bounds=row.getBoundingClientRect();
        const cell=row.cells[3].getBoundingClientRect();
        const button=row.querySelector('button').getBoundingClientRect();
        return {left:cell.left, inside:button.width>0 && button.height>0 &&
          button.left>=bounds.left && button.right<=bounds.right &&
          button.top>=bounds.top && button.bottom<=bounds.bottom};
      }));
      assert.ok(cells.length>0 && cells.every(cell=>cell.inside));
      if (header) assert.ok(cells.every(cell=>Math.abs(cell.left-header.x)<2));
      sample.actionRows=cells.length;
    }
    const first=actions.first();
    await first.click();
    await page.getByText(new RegExp(id+'$')).waitFor();
    assert.equal(await detail.locator('h2').textContent(),title);
    sample.panel=await detail.boundingBox();
    const list=await page.locator('.results-panel').boundingBox();
    assert.ok(sample.panel.x>=0 && sample.panel.x+sample.panel.width<=width);
    await shot(`${fixture}-${width}`);
    if (!drawer) {
      assert.ok(sample.panel.x>=list.x+list.width);
      assert.equal(await close.isVisible(),false);
      return;
    }
    assert.equal(await detail.evaluate(el=>getComputedStyle(el).position),'fixed');
    if(width>=1024) assert.ok(sample.panel.x>=width/2);
    await close.click();
    await detail.waitFor({state:'hidden'});
    assert.ok(await focused(first));
    await page.keyboard.press('Enter');
    await detail.waitFor();
    await page.keyboard.press('Escape');
    await detail.waitFor({state:'hidden'});
    assert.ok(await focused(first));
    await first.click();
    await close.focus();
    await page.keyboard.press('Enter');
    await detail.waitFor({state:'hidden'});
    assert.ok(await focused(first));
    sample.dismissAndFocus=true;
    if (width===390) await shot(`${fixture}-dismiss`);
  };
  try {
    await page.goto(origin); await count(8);
    result.initial=await names.allTextContents();
    result.defaultStatus=await page.locator('select option:checked').textContent();
    assert.equal(result.defaultStatus,'全部状态');
    assert.ok(await page.getByText('下一页').isDisabled());
    for (const width of [1440,1280,1024,1023,768,390]) await checkLayout(width,'接入规范.md','doc-1001');
    await page.reload();await count(8);
    assert.equal(await detail.isVisible(),false);
    await actions.nth(1).click(); await page.getByText(/doc-1002/).waitFor();
    await page.keyboard.press('Escape'); await detail.waitFor({state:'hidden'});
    assert.ok(await focused(actions.nth(1)));
    await resize(1440);
    if(layout==='B') await page.getByText(/doc-1002/).waitFor();
    await search('FAILED','',3);
    assert.deepEqual(await names.allTextContents(),['接入规范.md','权限设计说明.md','告警响应流程.md']);
    assert.deepEqual(await page.locator('.results-panel .status').allTextContents(),['失败','失败','失败']);
    for (const [index,id,reason] of [[1,'doc-1005','表格列数不一致'],[0,'doc-1001','第 18 行存在未闭合代码块']]) {
      await actions.nth(index).click(); await page.getByText(new RegExp(id)).waitFor();
      assert.equal(await detail.locator('.failure-reason').innerText(),reason);
      if(index===0) await shot('filtered');
      if(layout==='A') await close.click();
    }
    await search('FAILED','接入',1);assert.deepEqual(await names.allTextContents(),['接入规范.md']);
    await search('','不存在的文件',0);await page.getByText('没有匹配的文档。').waitFor();
    assert.ok(result.requests.some(([,status,url])=>status===200&&new URL(url).searchParams.get('status')==='FAILED'));
    fixture='browser-only';
    const docs=Array.from({length:24},(_,i)=>({id:`doc-${String(i+1).padStart(3,'0')}`,name:i===0?'跨部门接口规范-'+ '超长文档名称和版本说明'.repeat(9)+'.md':`测试-${i+1}.md`,status:i%2===0?'FAILED':'READY',updatedAt:'2026-12-16T10:20:00Z',errorMessage:i%2===0?'格式无法识别':null}));
    await page.route(origin+'/api/documents**',async route=>{
      const {pathname,searchParams:q}=new URL(route.request().url());
      if(pathname==='/api/documents'){
        const page=Number(q.get('page')),size=Number(q.get('size')),match=docs.filter(d=>!q.get('status')||q.get('status')===d.status);
        return route.fulfill({json:{items:match.slice((page-1)*size,page*size),total:match.length,page,size}});
      }
      return route.fulfill({json:docs.find(d=>d.id===pathname.split('/').pop())});
    });
    await page.reload();await count(10);
    const next=page.getByText('下一页');
    await next.click();await page.getByText('测试-11.md',{exact:true}).first().waitFor();
    await next.click();await count(4);
    await search('FAILED','',10);
    assert.equal(await page.locator('.record-count').innerText(),'12 条记录');
    assert.equal(await page.locator('.pagination span').innerText(),'第 1 / 2 页');
    await next.click();await count(2);
    assert.equal(await page.locator('.pagination span').innerText(),'第 2 / 2 页');
    await page.getByText('上一页').click();await count(10);
    assert.ok([1,2].every(n=>result.requests.some(([mode,status,href])=>{
      const q=new URL(href).searchParams;
      return mode==='browser-only'&&status===200&&q.get('status')==='FAILED'&&q.get('page')===String(n)&&q.get('size')==='10';
    })));
    for(const width of [1440,1280,1024,1023,768,390]) await checkLayout(width,docs[0].name,docs[0].id);
    assert.ok(result.requests.every(([,status])=>status===200));
    assert.deepEqual(result.errors,[]);
    result.passed=true;
  } catch(e) {
    result.failure=e.message;
    console.error(layout,e.message);
    process.exitCode=1;
  } finally {await page.close()}
  return result;
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true,chromiumSandbox:true});
  const report={browser:browser.version()};
  try {
    for(const [layout,port] of [['B',5173],['A',5174]]) {
      report[layout]=await inspect(browser,layout,port);
      console.log(layout,report[layout].widths.length,'samples',report[layout].errors);
    }
    assert.deepEqual(report.A.initial,report.B.initial);
  } finally {
    await browser.close();
    fs.writeFileSync(path.join(folder,'results.json'),JSON.stringify(report,null,2));
  }
})();

const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const path = require('node:path');
const {chromium} = require(process.env.PW_LOCAL || 'playwright');
const root = path.resolve(__dirname, '../artifacts/m1-export-verified-2');
const children = [];
const ports = [5273, 5274];
function start(layout, port) {
  const project = path.join(root, layout);
  const child = spawn(process.execPath, [path.join(project, 'node_modules/vite/bin/vite.js'), '--host', '127.0.0.1', '--port', String(port), '--strictPort'], {cwd:project,stdio:['ignore','ignore','pipe'],windowsHide:true});
  child.stderr.on('data',chunk=>process.stderr.write(chunk)); children.push(child);
}
async function main() {
  for (const [layout,port] of [['documents-b-split',ports[0]],['documents-a-table',ports[1]]]) start(layout,port);
  for (const port of ports) {
    let ready=false;
    for (let attempt=0;attempt<60;attempt++) {
      try { const response=await fetch(`http://127.0.0.1:${port}`); if(response.ok){ready=true;break;} } catch {}
      await new Promise(resolve=>setTimeout(resolve,150));
    }
    assert.ok(ready, `Vite did not start on ${port}`);
  }
  const browser = await chromium.launch({channel:'chrome',headless:true,chromiumSandbox:true});
  const report = {};
  try {
    for (const [layout,port] of [['B',ports[0]],['A',ports[1]]]) {
      const page=await browser.newPage({viewport:{width:1440,height:900}});
      page.setDefaultTimeout(8000);
      const errors=[]; page.on('pageerror',error=>errors.push(error.message));
      const origin=`http://127.0.0.1:${port}`;
      await page.goto(origin); await page.locator('.document-name').first().waitFor();
      await page.waitForFunction(()=>document.querySelectorAll('.document-name').length===10);
      assert.equal(await page.locator('.record-count').innerText(),'23 条记录');
      assert.equal(await page.locator('.pagination span').innerText(),'第 1 / 3 页');
      let listFailures=1;
      await page.route(origin+'/api/documents?**',async route=>{
        const url=new URL(route.request().url());
        if(url.pathname==='/api/documents' && url.searchParams.get('name')==='接入' && listFailures-- > 0)
          return route.fulfill({status:500,contentType:'application/json',body:'{"message":"injected"}'});
        return route.continue();
      });
      await page.locator('select').selectOption('FAILED'); await page.locator('input').fill('接入');
      await page.locator('.primary-button').click();
      await page.getByText('列表加载失败：HTTP 500').waitFor();
      await page.getByRole('button',{name:'重试'}).click();
      await page.waitForFunction(()=>document.querySelectorAll('.document-name').length===2).catch(async error=>{console.error(await page.locator('body').innerText());throw error});
      assert.equal(await page.locator('select').inputValue(),'FAILED');
      assert.equal(await page.locator('input').inputValue(),'接入');
      await page.locator('select').selectOption(''); await page.locator('input').fill(''); await page.locator('.primary-button').click();
      await page.waitForFunction(()=>document.querySelectorAll('.document-name').length===10);
      let missing=1;
      await page.route(origin+'/api/documents/doc-016',async route=>missing-- > 0
        ? route.fulfill({status:404,contentType:'application/json',body:'{"message":"missing"}'})
        : route.continue());
      const actions=layout==='B'?page.locator('.document-row'):page.locator('.text-button');
      await actions.nth(1).click();
      await page.getByText('详情加载失败：HTTP 404').waitFor();
      await page.getByRole('button',{name:'重试详情'}).click();
      await page.locator('.detail-panel h2').getByText('周会纪要.docx').waitFor();
      if(layout==='A') await page.locator('.close-detail').click();
      await page.route(origin+'/api/documents/doc-017',async route=>{
        await new Promise(resolve=>setTimeout(resolve,350));
        await route.fulfill({json:{id:'doc-017',name:'接入规范.pdf',status:'FAILED',updatedAt:'2026-12-16T10:20:00Z',errorMessage:'格式无法识别'}});
      });
      await actions.nth(0).click(); if(layout==='A') await page.locator('.close-detail').click(); await actions.nth(1).click();
      await page.locator('.detail-panel h2').getByText('周会纪要.docx').waitFor();
      await page.waitForTimeout(450);
      assert.equal(await page.locator('.detail-panel h2').innerText(),'周会纪要.docx');
      assert.deepEqual(errors,[]);
      report[layout]={passed:true,listRetry:true,detailRetry:true,detail404:true,staleResponseIgnored:true,errors};
      await page.close();
    }
  } finally {await browser.close(); for(const child of children) child.kill();}
  console.log(JSON.stringify(report,null,2));
}
main().catch(error=>{console.error(error);process.exitCode=1;for(const child of children)child.kill()});

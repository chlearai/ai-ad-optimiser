'use strict';
const outcomes=['No Answer','Busy','Declined','Inactivity','Voicemail','AI / Technical Error','Unknown Error','ASR Error'];
exports.retryOutcomes=kind=>kind==='lead'?['No Answer','Busy','Declined']:['No Answer'];
exports.retryIntervalMinutes=kind=>kind==='lead'?20:60;
exports.configure=async function(page,totalAttempts=2,kind='payment'){
  if(![1,2].includes(totalAttempts) && !(kind==='payment' && totalAttempts===3))throw new Error('Invalid remaining attempt budget');
  const toggle=page.locator('#retry-toggle');
  if(totalAttempts===1){
    if(!(await toggle.locator('span').getAttribute('class')).includes('translate-x-[2px]'))await toggle.click();
    if(!(await toggle.locator('span').getAttribute('class')).includes('translate-x-[2px]'))throw new Error('Carried Attempt 2 must have retries off');
    return;
  }
  if(!(await toggle.locator('span').getAttribute('class')).includes('translate-x-[22px]')) {
    // The observed switch uses translate-x-[2px] when off.
    if((await toggle.locator('span').getAttribute('class')).includes('translate-x-[2px]')) await toggle.click();
  }
  const attempts=page.getByText('Retry Attempts',{exact:true}).locator('..').locator('..');
  for(let i=0;i<5;i++) {
    const value=Number((await attempts.locator('span').innerText()).trim());
    if(value===totalAttempts-1) break;
    if(!Number.isFinite(value)||value<1) throw new Error('Cannot verify Samvaad retry count');
    await attempts.getByRole('button').nth(value<totalAttempts-1?1:0).click();
  }
  if((await attempts.locator('span').innerText()).trim()!==String(totalAttempts-1)) throw new Error('Retry count verification failed');
  const decrease=page.getByRole('button',{name:'Decrease retry interval',exact:true});
  const interval=decrease.locator('..').locator('span');
  const target=exports.retryIntervalMinutes(kind);
  const intervalMinutes=async()=>{
    const label=(await interval.innerText()).trim();
    const match=label.match(/^(?:(\d+)h)?\s*(?:(\d+)m)?$/);
    if(!match || !label) throw new Error('Unknown retry interval');
    return Number(match[1]||0)*60+Number(match[2]||0);
  };
  for(let i=0;i<30;i++) {
    const value=await intervalMinutes();
    if(value===target) break;
    const increase=value<target;
    const button=increase?page.getByRole('button',{name:'Increase retry interval',exact:true}):decrease;
    if(!await button.isEnabled()) throw new Error(`Cannot set retry interval to ${target} minutes`);
    await button.click();
  }
  if(await intervalMinutes()!==target) throw new Error('Retry interval verification failed');
  for(const label of outcomes) {
    const button=page.getByRole('button',{name:label,exact:true});
    const selected=(await button.getAttribute('class')).includes('border-primary');
    const wanted=exports.retryOutcomes(kind).includes(label);
    if(selected!==wanted) await button.click();
    if((await button.getAttribute('class')).includes('border-primary')!==wanted) throw new Error('Retry outcome verification failed');
  }
};

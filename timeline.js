const stages={
1:{title:'Record baseline',detail:'Sample B is held out. The ledger records the original membership.',outcome:'Ledger accepts v1'},
2:{title:'Refresh without the sample',detail:'Sample B is absent, but its holdout history is preserved. Absence is not permission to train.',outcome:'Ledger accepts v2'},
3:{title:'Reject the historical crossing',detail:'Sample B is proposed for training. The historical exposure gate blocks the revision, and the ledger remains unchanged.',outcome:'Candidate rejected · history unchanged'}
};
let activeRevision=null;
function select(n){
  const changed=activeRevision!==null&&activeRevision!==n;
  activeRevision=n;
  document.querySelectorAll('[data-col]').forEach(e=>e.classList.toggle('selected',e.dataset.col===n));
  document.querySelectorAll('[data-step]').forEach(e=>e.setAttribute('aria-pressed',String(e.dataset.step===n)));
  document.getElementById('stage-indicator').textContent='Revision v'+n;
  document.getElementById('stage-title').textContent=stages[n].title;
  document.getElementById('step-detail').textContent=stages[n].detail;
  const out=document.getElementById('stage-outcome');out.textContent=stages[n].outcome;out.classList.toggle('blocked',n==='3');
  // Only user-selected revision changes animate. Column, explanation and
  // outcome update immediately; GSAP reinforces the changed selection.
  const selected=Array.from(document.querySelectorAll('[data-col].selected'));
  const detail=document.querySelector('.ledger-detail');
  if(window.gsap){
    gsap.killTweensOf([...document.querySelectorAll('[data-col]'),detail]);
    gsap.set([...document.querySelectorAll('[data-col]'),detail],{clearProps:"transform,opacity"});
    if(changed&&!window.matchMedia('(prefers-reduced-motion: reduce)').matches){
      gsap.timeline({defaults:{ease:'power2.out',overwrite:'auto'}})
        .fromTo(selected,{scale:0.98},{scale:1,duration:0.24,stagger:0.035,clearProps:'transform'})
        .fromTo(detail,{opacity:0.8,x:5},{opacity:1,x:0,duration:0.22,clearProps:'opacity,transform'},'-=0.12');
    }
  }
}
document.querySelectorAll('[data-step]').forEach(e=>e.addEventListener('click',()=>select(e.dataset.step)));select('1');

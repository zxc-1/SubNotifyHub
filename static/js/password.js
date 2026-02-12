(function(){
  const $ = (id)=>document.getElementById(id);
  const alertBox = $('pwAlert');
  const form = $('pwForm');
  const btn = $('btnChangePw');
  const spin = btn ? btn.querySelector('.btn-spin') : null;
  const btnReset = $('btnResetPw');

  function show(msg, ok){
    if(!alertBox) return;
    alertBox.style.display = 'block';
    alertBox.style.background = ok ? 'rgba(95,255,152,.10)' : 'rgba(255,77,79,.12)';
    alertBox.style.borderColor = ok ? 'rgba(95,255,152,.20)' : 'rgba(255,77,79,.25)';
    alertBox.textContent = msg;
  }
  function setLoading(v){
    if(!btn) return;
    btn.disabled = v;
    if(spin) spin.style.display = v ? 'inline-block' : 'none';
  }

  async function changePassword(){
    const mustChange = !!(window.__PW_CTX__ && window.__PW_CTX__.must_change_password);
    const current_password = (mustChange ? '' : ($('current_password')?.value||'')).trim();
    const new_password = ($('new_password')?.value||'').trim();
    const new_password2 = ($('new_password2')?.value||'').trim();
    if(new_password.length < 8){
      show('新密码至少 8 位', false); return;
    }
    if(new_password !== new_password2){
      show('两次输入的新密码不一致', false); return;
    }
    setLoading(true);
    try{
      const payload = { new_password };
      if(current_password) payload.current_password = current_password;
      const r = await fetch('/admin/change-password', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify(payload)
      });
      const data = await r.json().catch(()=>({}));
      if(!r.ok || !data.ok){
        show((data && data.detail) ? String(data.detail) : '修改失败', false);
        return;
      }
      show('密码已更新，正在返回首页…', true);
      setTimeout(()=>{ window.location.href='/admin'; }, 700);
    }catch(err){
      show('网络错误：' + (err && err.message ? err.message : err), false);
    }finally{
      setLoading(false);
    }
  }

  async function resetPassword(){
    if(!confirm('确定要重置密码吗？系统将生成一个新密码，并要求下次登录修改。')){
      return;
    }
    btnReset && (btnReset.disabled = true);
    try{
      const r = await fetch('/admin/reset-password', { method:'POST' });
      const data = await r.json().catch(()=>({}));
      if(!r.ok || !data.ok){
        show((data && data.detail) ? String(data.detail) : '重置失败', false);
        return;
      }
      const pw = data.new_password || '';
      // Show once, encourage copy
      show('新密码：' + pw + '（请立刻复制保存）', true);
    }catch(err){
      show('网络错误：' + (err && err.message ? err.message : err), false);
    }finally{
      btnReset && (btnReset.disabled = false);
    }
  }

  if(form){
    form.addEventListener('submit', (e)=>{ e.preventDefault(); alertBox && (alertBox.style.display='none'); changePassword(); });
  }
  if(btnReset){
    btnReset.addEventListener('click', ()=>{ alertBox && (alertBox.style.display='none'); resetPassword(); });
  }
})();

(function(){
  const $ = (id)=>document.getElementById(id);
  const form = $('loginForm');
  const alertBox = $('loginAlert');
  const btn = $('btnLogin');
  const spin = btn ? btn.querySelector('.btn-spin') : null;
  const togglePw = $('togglePw');

  function showAlert(msg){
    if(!alertBox) return;
    alertBox.setAttribute('role', 'alert');
    alertBox.setAttribute('aria-live', 'assertive');
    alertBox.textContent = msg;
    alertBox.style.display = 'block';
  }
  function setLoading(v){
    if(!btn) return;
    btn.disabled = v;
    btn.setAttribute('aria-busy', v ? 'true' : 'false');
    if(spin) spin.style.display = v ? 'inline-block' : 'none';
  }

  if(togglePw){
    togglePw.setAttribute('aria-pressed', 'false');
    togglePw.addEventListener('click', ()=>{
      const pw = $('password');
      if(!pw) return;
      const show = pw.type === 'password';
      pw.type = show ? 'text' : 'password';
      togglePw.setAttribute('aria-pressed', show ? 'true' : 'false');
    });
  }

  if(window.__FLASH__ && window.__FLASH__.message){
    showAlert(window.__FLASH__.message);
  }

  if(form){
    form.addEventListener('submit', async (e)=>{
      e.preventDefault();
      alertBox && (alertBox.style.display='none');
      const username = ($('username')?.value||'').trim();
      const password = ($('password')?.value||'').trim();
      if(!username || !password){
        showAlert('请输入用户名和密码');
        return;
      }
      setLoading(true);
      try{
        const data = await window.adminApi.auth.login({ username, password });
        if(data && data.must_change_password){
          window.location.href = '/admin/password';
        }else{
          window.location.href = '/admin';
        }
      }catch(err){
        showAlert('网络错误：' + (err && err.message ? err.message : err));
      }finally{
        setLoading(false);
      }
    });
  }
})();

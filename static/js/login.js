(function(){
  const $ = (id)=>document.getElementById(id);
  const form = $('loginForm');
  const alertBox = $('loginAlert');
  const btn = $('btnLogin');
  const spin = btn ? btn.querySelector('.btn-spin') : null;
  const togglePw = $('togglePw');

  function showAlert(msg){
    if(!alertBox) return;
    alertBox.textContent = msg;
    alertBox.style.display = 'block';
  }
  function setLoading(v){
    if(!btn) return;
    btn.disabled = v;
    if(spin) spin.style.display = v ? 'inline-block' : 'none';
  }

  if(togglePw){
    togglePw.addEventListener('click', ()=>{
      const pw = $('password');
      if(!pw) return;
      pw.type = (pw.type === 'password') ? 'text' : 'password';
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
        const r = await fetch('/admin/login', {
          method:'POST',
          headers:{'Content-Type':'application/json'},
          body: JSON.stringify({username, password})
        });
        const data = await r.json().catch(()=>({}));
        if(!r.ok || !data.ok){
          showAlert((data && data.detail) ? String(data.detail) : '登录失败');
          return;
        }
        if(data.must_change_password){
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

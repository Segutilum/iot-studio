const form = document.getElementById('auth-form');
form.onsubmit = async e => {
  e.preventDefault();
  const register = location.pathname.endsWith('/register.html');
  const message = document.getElementById('message'), button = form.querySelector('button');
  if (register && form.confirm.value !== form.password.value) { message.textContent = '两次密码不一致'; return; }
  button.disabled = true;
  try {
    await Api.request(register ? '/api/register' : '/api/login', 'POST', { username: form.username.value, password: form.password.value });
    location.href = register ? '/login.html' : '/';
  } catch (e) { message.textContent = e.message; }
  finally { button.disabled = false; }
};

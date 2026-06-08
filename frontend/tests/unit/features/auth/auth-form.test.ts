import { mount } from '@vue/test-utils'
import { describe, it, expect } from 'vitest'
import AuthForm from '@/features/auth/AuthForm.vue'

// AuthForm 抽离后的契约:中性结构表单,出 submit 事件,校验内聚。
// 登录编排(authApi/router/redirect)留在页面层,保证抽离零行为回归。

function mountForm(props: Record<string, unknown> = {}) {
  return mount(AuthForm, { props, attachTo: document.body })
}

describe('AuthForm', () => {
  it('renders username + password inputs and a submit button', () => {
    const wrapper = mountForm()
    expect(wrapper.find('input[autocomplete="username"]').exists()).toBe(true)
    expect(wrapper.find('input[autocomplete="current-password"]').exists()).toBe(true)
    expect(wrapper.find('button[type="submit"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('does not emit submit when username is empty (shows validation)', async () => {
    const wrapper = mountForm()
    await wrapper.find('input[autocomplete="username"]').setValue('')
    await wrapper.find('input[autocomplete="current-password"]').setValue('pw')
    await wrapper.find('form').trigger('submit')
    expect(wrapper.emitted('submit')).toBeFalsy()
    wrapper.unmount()
  })

  it('does not emit submit when password is empty', async () => {
    const wrapper = mountForm()
    await wrapper.find('input[autocomplete="username"]').setValue('admin')
    await wrapper.find('form').trigger('submit')
    expect(wrapper.emitted('submit')).toBeFalsy()
    wrapper.unmount()
  })

  it('emits submit with trimmed credentials when both filled', async () => {
    const wrapper = mountForm()
    await wrapper.find('input[autocomplete="username"]').setValue('  admin  ')
    await wrapper.find('input[autocomplete="current-password"]').setValue('  secret  ')
    await wrapper.find('form').trigger('submit')
    const events = wrapper.emitted('submit')
    expect(events).toBeTruthy()
    expect(events?.[0]?.[0]).toEqual({ username: 'admin', password: 'secret' })
    wrapper.unmount()
  })

  it('toggles password visibility via the eye button', async () => {
    const wrapper = mountForm()
    const pw = wrapper.find('input[autocomplete="current-password"]')
    expect(pw.attributes('type')).toBe('password')
    await wrapper.find('.eye').trigger('click')
    expect(wrapper.find('input[autocomplete="current-password"]').attributes('type')).toBe('text')
    wrapper.unmount()
  })

  it('shows external error message passed via prop', () => {
    const wrapper = mountForm({ error: '用户名或密码错误' })
    expect(wrapper.find('.alert').text()).toContain('用户名或密码错误')
    wrapper.unmount()
  })

  it('disables inputs and shows busy label when submitting', () => {
    const wrapper = mountForm({ submitting: true })
    expect(wrapper.find('input[autocomplete="username"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('button[type="submit"]').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})

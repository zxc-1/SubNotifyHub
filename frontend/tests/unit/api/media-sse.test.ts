import { describe, expect, it } from 'vitest'
import { SseParser } from '@/api/media/sse'
import { RevisionGate } from '@/api/media/revision'

describe('SseParser', () => {
  it('按空行分帧，处理 id / event / data', () => {
    const parser = new SseParser()
    const messages = parser.feed('id: 42\nevent: job.updated\ndata: {"a":1}\n\n')
    expect(messages).toEqual([{ id: '42', event: 'job.updated', data: '{"a":1}' }])
  })

  it('一帧拆在两次读取之间也能拼回来，包括字段名被拆开', () => {
    const parser = new SseParser()
    expect(parser.feed('id: 7\nev')).toEqual([])
    expect(parser.feed('ent: job.created\nda')).toEqual([])
    expect(parser.feed('ta: {"x":')).toEqual([])
    expect(parser.feed('2}\n')).toEqual([])
    expect(parser.feed('\n')).toEqual([{ id: '7', event: 'job.created', data: '{"x":2}' }])
  })

  it('多行 data 用换行拼接；冒号后只去掉一个空格', () => {
    const parser = new SseParser()
    expect(parser.feed('data: line1\ndata:  line2\ndata:line3\n\n')).toEqual([
      { event: 'message', data: 'line1\n line2\nline3' },
    ])
  })

  it('注释心跳不产生事件；retry 解析成毫秒数', () => {
    const parser = new SseParser()
    expect(parser.feed(': keepalive\n\n')).toEqual([])
    expect(parser.feed('retry: 5000\n\n')).toEqual([{ event: 'message', data: '', retry: 5000 }])
    expect(parser.feed('retry: abc\ndata: x\n\n')).toEqual([{ event: 'message', data: 'x' }])
  })

  it('CRLF 和单独的 CR 都算换行，CRLF 被拆在两次读取之间也只算一次', () => {
    const parser = new SseParser()
    expect(parser.feed('data: a\r')).toEqual([])
    expect(parser.feed('\n\r\n')).toEqual([{ event: 'message', data: 'a' }])
    expect(parser.feed('data: b\r\rdata: c\r\n\r\n')).toEqual([
      { event: 'message', data: 'b' },
      { event: 'message', data: 'c' },
    ])
  })

  it('只有 id 的帧也要报出来，好让调用方记住游标', () => {
    const parser = new SseParser()
    expect(parser.feed('id: 9\n\n')).toEqual([{ id: '9', event: 'message', data: '' }])
  })
})

describe('RevisionGate', () => {
  it('同一对象只接受更大的 revision', () => {
    const gate = new RevisionGate()
    expect(gate.accept('job:1', 3)).toBe(true)
    expect(gate.accept('job:1', 3)).toBe(false)
    expect(gate.accept('job:1', 2)).toBe(false)
    expect(gate.accept('job:1', 4)).toBe(true)
    expect(gate.accept('job:2', 1)).toBe(true)
  })

  it('没有 revision 的事件照常接受；重读列表后以服务端版本为准', () => {
    const gate = new RevisionGate()
    expect(gate.accept('log', undefined)).toBe(true)
    gate.accept('job:1', 9)
    gate.set('job:1', 5)
    expect(gate.accept('job:1', 6)).toBe(true)
    gate.clear()
    expect(gate.accept('job:1', 1)).toBe(true)
  })

  it('peek 读出已知的最大 revision，没见过返回 undefined', () => {
    const gate = new RevisionGate()
    expect(gate.peek('job:1')).toBeUndefined()
    gate.accept('job:1', 4)
    gate.accept('job:1', 2)
    expect(gate.peek('job:1')).toBe(4)
  })
})

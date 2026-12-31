import fs from 'fs'
import path from 'path'
import { parse } from '@vue/compiler-dom'

/**
 * A `Context` or `Modal` moves itself to the body. In a slot that Vue compares child
 * by child, the next child marks the place of an element that comes back, and a place
 * in the body fails with "Failed to execute 'insertBefore' on 'Node'". There, the
 * window goes before everything that comes and goes.
 */
const modules = path.resolve(__dirname, '../../../modules')
const COMPARED_BY_CHILD = [
  'client-only',
  'keep-alive',
  'suspense',
  'transition',
  'transition-group',
]

const MAY_COMPARE = new RegExp(
  `<(${COMPARED_BY_CHILD.join('|')}|ClientOnly|KeepAlive|Transition)\\b|<template[^>]*v-(if|else-if|for)=[^>]*(#|v-slot)`,
  'i'
)

const kebab = (tag) => tag.replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase()
const elements = (node) =>
  (node.children || []).filter(({ type }) => type === 1)
const directive = (node, ...names) =>
  node.props.some(({ type, name }) => type === 7 && names.includes(name))

const templates = Object.fromEntries(
  fs
    .readdirSync(modules, { recursive: true })
    .filter((file) => file.endsWith('.vue'))
    .map((file) => [
      file.replaceAll('\\', '/'),
      fs
        .readFileSync(path.join(modules, file), 'utf8')
        .match(/<template[^>]*>([\s\S]*)<\/template>/)?.[1],
    ])
    .filter(([, template]) => template)
)

/** `Context`, `Modal` and every component that has one of these as its root. */
const movingComponents = () => {
  const moving = new Set(['context', 'modal'])
  let size = 0
  while (size !== moving.size) {
    size = moving.size
    for (const [file, template] of Object.entries(templates)) {
      const root = template.match(/^\s*<([\w-]+)/)?.[1]
      if (root && moving.has(kebab(root))) {
        moving.add(kebab(path.basename(file, '.vue')))
      }
    }
  }
  return moving
}

test('nothing that comes and goes is placed before a window', () => {
  const moving = movingComponents()
  expect(moving.size).toBeGreaterThan(50)
  const found = []
  const check = (file, node, compared) => {
    const children = elements(node)
    const first = children.findIndex((child) =>
      directive(child, 'if', 'else-if', 'else')
    )
    const last = children.findLastIndex(({ tag }) => moving.has(kebab(tag)))
    if (compared && first !== -1 && first < last) {
      found.push(`${file}: ${children[last].tag}`)
    }
    for (const child of children) {
      const conditionalSlot =
        directive(child, 'slot') && directive(child, 'if', 'else-if', 'for')
      check(
        file,
        child,
        compared ||
          conditionalSlot ||
          COMPARED_BY_CHILD.includes(kebab(child.tag))
      )
    }
  }
  Object.entries(templates)
    .filter(([, template]) => MAY_COMPARE.test(template))
    .forEach(([file, template]) => check(file, parse(template), false))

  expect(found).toEqual([])
})

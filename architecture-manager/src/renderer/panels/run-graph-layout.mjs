// Pure layout for the run graph panel (方案 P2). No DOM, no React, no IO: node:test can
// verify coordinates directly, which the panel rendering itself cannot be tested for.
import dagre from 'dagre';

const NODE_WIDTH = 180;
const NODE_HEIGHT = 56;

export function layoutGraph({ nodes, edges, rankdir = 'LR', nodesep = 40, ranksep = 80 } = {}) {
  const graph = new dagre.graphlib.Graph();
  graph.setGraph({ rankdir, nodesep, ranksep, marginx: 20, marginy: 20 });
  graph.setDefaultEdgeLabel(() => ({}));
  const ids = [];
  for (const node of nodes || []) {
    if (!node || typeof node.id !== 'string') continue;
    graph.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
    ids.push(node.id);
  }
  for (const edge of edges || []) {
    if (!edge || typeof edge.from !== 'string' || typeof edge.to !== 'string') continue;
    if (!graph.hasNode(edge.from) || !graph.hasNode(edge.to)) continue;
    graph.setEdge(edge.from, edge.to);
  }
  dagre.layout(graph);
  const positions = {};
  let maxX = 0;
  let maxY = 0;
  for (const id of ids) {
    const laid = graph.node(id);
    if (!laid || typeof laid.x !== 'number' || typeof laid.y !== 'number') continue;
    positions[id] = { x: laid.x - NODE_WIDTH / 2, y: laid.y - NODE_HEIGHT / 2, width: NODE_WIDTH, height: NODE_HEIGHT };
    maxX = Math.max(maxX, laid.x + NODE_WIDTH / 2);
    maxY = Math.max(maxY, laid.y + NODE_HEIGHT / 2);
  }
  return {
    positions,
    bounds: { width: maxX, height: maxY },
    ranked: Object.keys(positions).length,
    nodeSize: { width: NODE_WIDTH, height: NODE_HEIGHT }
  };
}

import x6 from '@antv/x6';
console.log(Object.keys(x6.Graph.getRegistry ? x6.Graph.getRegistry() : x6.Registry.Tool.registry.data));

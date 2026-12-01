ckan.module('csa-lineage', function () {
    'use strict';
    const svgNS = 'http://www.w3.org/2000/svg';
    const colors = {has_derivation: '#2572b4', dependency_of: '#66529c', parent_of: '#526777', related_to: '#526777'};

    function svgElement(name, attributes) {
        const element = document.createElementNS(svgNS, name);
        Object.entries(attributes).forEach(([key, value]) => element.setAttribute(key, value));
        return element;
    }

    function roundedPath(points) {
        let path = `M ${points[0].x} ${points[0].y}`;
        for (let i = 1; i < points.length - 1; i++) {
            const previous = points[i - 1], point = points[i], next = points[i + 1];
            const before = Math.hypot(point.x - previous.x, point.y - previous.y);
            const after = Math.hypot(next.x - point.x, next.y - point.y);
            if (!before || !after) continue;
            const radius = Math.min(14, before / 2, after / 2);
            path += ` L ${point.x + (previous.x - point.x) * radius / before} ${point.y + (previous.y - point.y) * radius / before}`;
            path += ` Q ${point.x} ${point.y} ${point.x + (next.x - point.x) * radius / after} ${point.y + (next.y - point.y) * radius / after}`;
        }
        const last = points[points.length - 1];
        return path + ` L ${last.x} ${last.y}`;
    }

    return {
        initialize: function () {
            if (typeof dagre === 'undefined') return;
            const root = this.el[0];
            this.data = JSON.parse(root.querySelector('[data-lineage="data"]').textContent);
            this.graph = root.querySelector('[data-lineage="graph"]');
            this.canvas = root.querySelector('[data-lineage="canvas"]');
            this.connections = root.querySelector('[data-lineage="connections"]');
            this.cards = new Map(Array.from(root.querySelectorAll('[data-lineage-node]'), card => [card.dataset.lineageNode, card]));
            this.labels = new Map(Array.from(root.querySelectorAll('[data-lineage-edge]'), label => [label.dataset.lineageEdge, label]));
            this.visual = root.querySelector('[data-lineage="visual"]');
            this.list = root.querySelector('#lineage-list-panel');
            this.tabs = Array.from(root.querySelectorAll('[role="tab"]'));
            this.viewInput = document.getElementById('lineage-view');
            this.visual.hidden = false;
            try {
                this.draw();
            } catch (error) {
                this.visual.hidden = true;
                throw error;
            }
            this.list.setAttribute('role', 'tabpanel');
            this.list.setAttribute('aria-labelledby', 'lineage-list-tab');
            this.list.tabIndex = 0;
            this.tabs.forEach((tab, index) => {
                tab.addEventListener('click', () => this.selectView(tab.dataset.lineageView));
                tab.addEventListener('keydown', event => {
                    const next = {ArrowRight: (index + 1) % this.tabs.length,
                        ArrowLeft: (index + this.tabs.length - 1) % this.tabs.length,
                        Home: 0, End: this.tabs.length - 1}[event.key];
                    if (next === undefined) return;
                    event.preventDefault();
                    this.selectView(this.tabs[next].dataset.lineageView);
                    this.tabs[next].focus();
                });
            });
            this.selectView(this.viewInput.value);
            root.querySelector('[data-lineage="views"]').hidden = false;
            this.resizeObserver = new ResizeObserver(() => {
                if (!this.visual.hidden && this.graph.clientWidth !== this.width) this.draw();
            });
            this.resizeObserver.observe(this.graph);
            document.fonts.ready.then(() => {
                if (this.graph && !this.visual.hidden) this.draw();
            });
        },
        selectView: function (view) {
            this.visual.hidden = view !== 'graph';
            this.list.hidden = view !== 'list';
            this.tabs.forEach(tab => {
                const selected = tab.dataset.lineageView === view;
                tab.setAttribute('aria-selected', String(selected));
                tab.tabIndex = selected ? 0 : -1;
            });
            this.viewInput.value = view;
            if (view === 'graph') this.draw();
        },
        draw: function () {
            this.width = this.graph.clientWidth;
            const cardWidth = Math.max(220, Math.min(310, this.width < 600 ? this.width - 48 : (this.width - 96) / 2));
            const layout = new dagre.graphlib.Graph({multigraph: true});
            layout.setGraph({rankdir: 'TB', nodesep: 36, edgesep: 28, ranksep: 72, marginx: 24, marginy: 24});
            this.cards.forEach((card, id) => {
                card.style.width = cardWidth + 'px';
                layout.setNode(id, {width: card.offsetWidth, height: card.offsetHeight});
            });
            this.data.edges.forEach(edge => {
                const label = this.labels.get(edge.id);
                layout.setEdge(edge.source, edge.target, {
                    width: label.offsetWidth + 12, height: label.offsetHeight + 8, labelpos: 'c'
                }, edge.id);
            });
            dagre.layout(layout);
            const width = Math.max(this.width, Math.ceil(layout.graph().width));
            const offset = (width - layout.graph().width) / 2;
            const height = Math.ceil(layout.graph().height);
            this.canvas.style.width = width + 'px';
            this.canvas.style.height = height + 'px';
            this.connections.setAttribute('width', width);
            this.connections.setAttribute('height', height);
            this.connections.replaceChildren();
            const defs = svgElement('defs', {});
            Object.entries(colors).forEach(([kind, color]) => {
                const marker = svgElement('marker', {
                    id: 'lineage-arrow-' + kind, viewBox: '0 0 10 10', refX: 9, refY: 5,
                    markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse'
                });
                marker.appendChild(svgElement('path', {d: 'M 0 0 L 10 5 L 0 10 Z', fill: color}));
                defs.appendChild(marker);
            });
            this.connections.appendChild(defs);
            this.data.edges.forEach(edge => {
                const position = layout.edge({v: edge.source, w: edge.target, name: edge.id});
                const points = position.points.map(point => ({x: point.x + offset, y: point.y}));
                const attributes = {d: roundedPath(points), fill: 'none', stroke: colors[edge.relation_type], 'stroke-width': 2};
                if (edge.directed) attributes['marker-end'] = 'url(#lineage-arrow-' + edge.relation_type + ')';
                if (!edge.directed || edge.relation_type === 'parent_of') attributes['stroke-dasharray'] = '6 4';
                this.connections.appendChild(svgElement('path', attributes));
                const label = this.labels.get(edge.id);
                label.style.left = (position.x + offset) + 'px';
                label.style.top = position.y + 'px';
                label.style.color = colors[edge.relation_type];
            });
            const ordered = Array.from(this.cards).sort(([a], [b]) => layout.node(a).y - layout.node(b).y || layout.node(a).x - layout.node(b).x);
            ordered.forEach(([id, card]) => {
                const position = layout.node(id);
                card.style.left = (position.x - position.width / 2 + offset) + 'px';
                card.style.top = (position.y - position.height / 2) + 'px';
                if (!this.ordered) this.canvas.appendChild(card);
            });
            this.ordered = true;
        },
        teardown: function () {
            if (this.resizeObserver) this.resizeObserver.disconnect();
            this.graph = null;
        }
    };
});

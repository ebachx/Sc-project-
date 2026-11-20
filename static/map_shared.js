const SchoolMap = (function () {
    const ns = 'http://www.w3.org/2000/svg';
    const drawOrder = { room: 0, wall: 1, marker: 2, text: 3 };
    const neutralColor = '#9CA3AF';
    const selectedColor = '#2563EB';
    const highlightColor = '#DC2626';

    function create(parent, name, attributes) {
        const node = document.createElementNS(ns, name);
        Object.keys(attributes || {}).forEach(key => node.setAttribute(key, attributes[key]));
        parent.appendChild(node);
        return node;
    }

    function fontSizeFor(width) {
        return width / 50;
    }

    function center(item) {
        if (item.kind === 'room') {
            return { x: item.x + item.width / 2, y: item.y + item.height / 2 };
        }
        return { x: item.x, y: item.y };
    }

    function displayName(item, stations, numbers) {
        const station = item.station_id ? stations[item.station_id] : null;
        let name = item.label || (station ? station.name : '');
        const number = item.station_id && numbers ? numbers[item.station_id] : null;
        if (number) {
            name = number + '. ' + name;
        }
        return name;
    }

    function drawRoom(group, item, context) {
        create(group, 'rect', {
            x: item.x,
            y: item.y,
            width: item.width,
            height: item.height,
            fill: context.station ? context.station.color : neutralColor,
            'fill-opacity': 0.4,
            stroke: context.picked ? selectedColor : (context.active ? highlightColor : '#374151'),
            'stroke-width': context.picked || context.active ? 5 : 2
        });
        const text = create(group, 'text', {
            x: item.x + item.width / 2,
            y: item.y + item.height / 2,
            'text-anchor': 'middle',
            'dominant-baseline': 'middle',
            'font-size': context.fontSize,
            fill: '#111827',
            'pointer-events': 'none'
        });
        text.textContent = context.name;
    }

    function drawWall(group, item, context) {
        const thickness = Math.max(4, context.fontSize / 3);
        if (context.editor) {
            create(group, 'line', {
                x1: item.x, y1: item.y, x2: item.x2, y2: item.y2,
                stroke: 'transparent',
                'stroke-width': context.fontSize * 1.5
            });
        }
        create(group, 'line', {
            x1: item.x, y1: item.y, x2: item.x2, y2: item.y2,
            stroke: context.picked ? selectedColor : '#111827',
            'stroke-width': thickness,
            'stroke-linecap': 'round'
        });
    }

    function drawMarker(group, item, context) {
        const radius = context.fontSize * 0.9;
        let stroke = context.station ? context.station.color : '#374151';
        if (context.active) {
            stroke = highlightColor;
        }
        if (context.picked) {
            stroke = selectedColor;
        }
        create(group, 'circle', {
            cx: item.x,
            cy: item.y,
            r: radius,
            fill: 'white',
            stroke: stroke,
            'stroke-width': context.picked || context.active ? 4 : 2
        });
        const icon = create(group, 'text', {
            x: item.x,
            y: item.y,
            'text-anchor': 'middle',
            'dominant-baseline': 'central',
            'font-size': radius * 1.2,
            'pointer-events': 'none'
        });
        icon.textContent = item.icon || '📍';
        if (context.name) {
            const caption = create(group, 'text', {
                x: item.x,
                y: item.y + radius + context.fontSize,
                'text-anchor': 'middle',
                'font-size': context.fontSize,
                fill: '#111827',
                'pointer-events': 'none'
            });
            caption.textContent = context.name;
        }
    }

    function drawText(group, item, context) {
        const size = context.fontSize * 1.3;
        const label = item.label || 'Text';
        if (context.editor) {
            const boxWidth = Math.max(label.length, 3) * size * 0.65;
            create(group, 'rect', {
                x: item.x - boxWidth / 2,
                y: item.y - size,
                width: boxWidth,
                height: size * 2,
                fill: 'transparent',
                stroke: context.picked ? selectedColor : 'none',
                'stroke-dasharray': '6 4'
            });
        }
        const text = create(group, 'text', {
            x: item.x,
            y: item.y,
            'text-anchor': 'middle',
            'dominant-baseline': 'middle',
            'font-size': size,
            'font-weight': 'bold',
            fill: '#111827',
            'pointer-events': 'none'
        });
        text.textContent = item.label || (context.editor ? 'Text' : '');
    }

    const painters = { room: drawRoom, wall: drawWall, marker: drawMarker, text: drawText };

    function draw(layer, elements, options) {
        const stations = options.stations || {};
        layer.innerHTML = '';
        const order = elements.map((item, index) => index);
        order.sort((a, b) => drawOrder[elements[a].kind] - drawOrder[elements[b].kind]);

        order.forEach(index => {
            const item = elements[index];
            const station = item.station_id ? stations[item.station_id] : null;
            let parent = layer;
            if (options.link && station && station.url) {
                parent = create(layer, 'a', { href: station.url });
            }
            const group = create(parent, 'g', options.editor ? { 'data-index': index } : {});
            painters[item.kind](group, item, {
                station: station,
                name: displayName(item, stations, options.numbers),
                fontSize: options.fontSize,
                editor: Boolean(options.editor),
                picked: options.selected === index,
                active: Boolean(options.highlightId) && item.station_id === options.highlightId
            });
        });
    }

    function createView(svg, width, height) {
        const view = { x: 0, y: 0, w: width, h: height };

        function apply() {
            view.x = Math.max(-view.w / 2, Math.min(width - view.w / 2, view.x));
            view.y = Math.max(-view.h / 2, Math.min(height - view.h / 2, view.y));
            svg.setAttribute('viewBox', [view.x, view.y, view.w, view.h].join(' '));
        }

        function unit() {
            return view.w / svg.getBoundingClientRect().width;
        }

        function toPoint(event) {
            const matrix = svg.getScreenCTM();
            if (!matrix) {
                return { x: 0, y: 0 };
            }
            const point = svg.createSVGPoint();
            point.x = event.clientX;
            point.y = event.clientY;
            const result = point.matrixTransform(matrix.inverse());
            return { x: result.x, y: result.y };
        }

        function zoom(factor, cx, cy) {
            const newWidth = Math.max(width / 10, Math.min(width * 1.5, view.w / factor));
            const ratio = newWidth / view.w;
            view.x = cx - (cx - view.x) * ratio;
            view.y = cy - (cy - view.y) * ratio;
            view.w = newWidth;
            view.h = newWidth * height / width;
            apply();
        }

        function panBy(dx, dy) {
            view.x -= dx;
            view.y -= dy;
            apply();
        }

        function reset() {
            view.x = 0;
            view.y = 0;
            view.w = width;
            view.h = height;
            apply();
        }

        function focusOn(x, y, scale) {
            view.w = width / scale;
            view.h = height / scale;
            view.x = x - view.w / 2;
            view.y = y - view.h / 2;
            apply();
        }

        return { state: view, apply, unit, toPoint, zoom, panBy, reset, focusOn };
    }

    function enableNavigation(svg, view) {
        const pointers = new Map();
        let moved = 0;
        let lastDistance = 0;
        svg.style.touchAction = 'none';

        svg.addEventListener('wheel', event => {
            event.preventDefault();
            const point = view.toPoint(event);
            view.zoom(event.deltaY < 0 ? 1.2 : 1 / 1.2, point.x, point.y);
        }, { passive: false });

        svg.addEventListener('pointerdown', event => {
            pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
            moved = 0;
            lastDistance = 0;
        });

        svg.addEventListener('pointermove', event => {
            const previous = pointers.get(event.pointerId);
            if (!previous) {
                return;
            }
            const current = { x: event.clientX, y: event.clientY };
            pointers.set(event.pointerId, current);

            if (pointers.size === 1) {
                const dx = current.x - previous.x;
                const dy = current.y - previous.y;
                moved += Math.abs(dx) + Math.abs(dy);
                if (moved > 8) {
                    view.panBy(dx * view.unit(), dy * view.unit());
                }
            } else if (pointers.size === 2) {
                const [a, b] = Array.from(pointers.values());
                const distance = Math.hypot(a.x - b.x, a.y - b.y);
                if (lastDistance) {
                    const middle = view.toPoint({ clientX: (a.x + b.x) / 2, clientY: (a.y + b.y) / 2 });
                    view.zoom(distance / lastDistance, middle.x, middle.y);
                }
                lastDistance = distance;
                moved += 20;
            }
        });

        function release(event) {
            pointers.delete(event.pointerId);
            lastDistance = 0;
        }

        svg.addEventListener('pointerup', release);
        svg.addEventListener('pointercancel', release);

        svg.addEventListener('click', event => {
            if (moved > 8) {
                event.preventDefault();
                event.stopPropagation();
            }
        }, true);
    }

    return { create, draw, center, fontSizeFor, createView, enableNavigation };
})();
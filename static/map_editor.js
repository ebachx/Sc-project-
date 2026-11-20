(function () {
    const config = window.mapConfig;
    const svg = document.getElementById('canvas');
    const layer = document.getElementById('elements');
    const handleLayer = document.getElementById('handles');
    const gridRect = document.getElementById('grid');
    const labelInput = document.getElementById('el-label');
    const stationSelect = document.getElementById('el-station');
    const iconSelect = document.getElementById('el-icon');
    const deleteButton = document.getElementById('el-delete');
    const infoText = document.getElementById('selection-info');
    const newIcon = document.getElementById('new-icon');
    const snapBox = document.getElementById('snap');
    const undoButton = document.getElementById('undo');
    const redoButton = document.getElementById('redo');
    const saveButton = document.getElementById('save-map');
    const toolName = document.getElementById('tool-name');
    const statusText = document.getElementById('status');
    const toolButtons = document.querySelectorAll('[data-tool]');
    const csrfToken = document.querySelector('meta[name="csrf-token"]').content;

    const view = SchoolMap.createView(svg, config.width, config.height);
    const fontSize = SchoolMap.fontSizeFor(config.width);
    const gridStep = Math.max(5, Math.round(config.width / 100));
    const kindNames = { room: 'Místnost', wall: 'Zeď', marker: 'Značka', text: 'Text' };
    const toolNames = { select: 'Výběr', room: 'Místnost', wall: 'Zeď', marker: 'Značka', text: 'Text' };
    const shortcuts = { v: 'select', r: 'room', w: 'wall', m: 'marker', t: 'text' };

    let elements = config.elements;
    let selected = null;
    let tool = 'select';
    let drag = null;
    let before = null;
    let history = [];
    let future = [];
    let dirty = false;
    let spaceDown = false;

    function clamp(value, min, max) {
        return Math.max(min, Math.min(max, value));
    }

    function snap(value) {
        return snapBox.checked ? Math.round(value / gridStep) * gridStep : value;
    }

    function pointFrom(event) {
        const point = view.toPoint(event);
        return {
            x: clamp(snap(point.x), 0, config.width),
            y: clamp(snap(point.y), 0, config.height)
        };
    }

    function begin() {
        before = JSON.stringify(elements);
    }

    function commit() {
        if (before !== null && before !== JSON.stringify(elements)) {
            history.push(before);
            if (history.length > 100) {
                history.shift();
            }
            future = [];
            dirty = true;
            statusText.textContent = 'Neuložené změny.';
        }
        before = null;
    }

    function undo() {
        if (!history.length) {
            return;
        }
        future.push(JSON.stringify(elements));
        elements = JSON.parse(history.pop());
        selected = null;
        dirty = true;
        statusText.textContent = 'Neuložené změny.';
        render();
    }

    function redo() {
        if (!future.length) {
            return;
        }
        history.push(JSON.stringify(elements));
        elements = JSON.parse(future.pop());
        selected = null;
        dirty = true;
        statusText.textContent = 'Neuložené změny.';
        render();
    }

    function newElement(kind, x, y) {
        return { kind: kind, x: x, y: y, width: 0, height: 0, x2: x, y2: y, label: '', icon: '', station_id: null };
    }

    function bounds(item) {
        if (item.kind === 'room') {
            return { minX: item.x, minY: item.y, maxX: item.x + item.width, maxY: item.y + item.height };
        }
        if (item.kind === 'wall') {
            return {
                minX: Math.min(item.x, item.x2),
                minY: Math.min(item.y, item.y2),
                maxX: Math.max(item.x, item.x2),
                maxY: Math.max(item.y, item.y2)
            };
        }
        return { minX: item.x, minY: item.y, maxX: item.x, maxY: item.y };
    }

    function handlePoints(item) {
        if (item.kind === 'room') {
            return {
                tl: [item.x, item.y],
                tr: [item.x + item.width, item.y],
                bl: [item.x, item.y + item.height],
                br: [item.x + item.width, item.y + item.height]
            };
        }
        if (item.kind === 'wall') {
            return { a: [item.x, item.y], b: [item.x2, item.y2] };
        }
        return {};
    }

    function drawHandles() {
        handleLayer.innerHTML = '';
        if (selected === null) {
            return;
        }
        const unit = view.unit();
        const points = handlePoints(elements[selected]);
        Object.keys(points).forEach(name => {
            SchoolMap.create(handleLayer, 'circle', {
                cx: points[name][0],
                cy: points[name][1],
                r: 7 * unit,
                fill: 'white',
                stroke: '#2563EB',
                'stroke-width': 2 * unit,
                'data-handle': name
            });
        });
    }

    function syncPanel() {
        const item = selected === null ? null : elements[selected];
        infoText.textContent = item ? 'Vybráno: ' + kindNames[item.kind] : 'Nic není vybráno.';
        labelInput.disabled = !item;
        stationSelect.disabled = !item || (item.kind !== 'room' && item.kind !== 'marker');
        iconSelect.disabled = !item || item.kind !== 'marker';
        deleteButton.disabled = !item;
        if (!item) {
            labelInput.value = '';
            stationSelect.value = '';
            return;
        }
        if (labelInput.value !== item.label) {
            labelInput.value = item.label;
        }
        stationSelect.value = item.station_id || '';
        iconSelect.value = item.icon || '';
    }

    function render() {
        SchoolMap.draw(layer, elements, {
            stations: config.stations,
            fontSize: fontSize,
            selected: selected,
            editor: true
        });
        drawHandles();
        syncPanel();
        undoButton.disabled = !history.length;
        redoButton.disabled = !future.length;
    }

    function setTool(name) {
        tool = name;
        toolButtons.forEach(button => {
            button.setAttribute('aria-pressed', button.dataset.tool === name ? 'true' : 'false');
        });
        toolName.textContent = toolNames[name];
    }

    function startPan(event) {
        drag = { type: 'pan', x: event.clientX, y: event.clientY };
    }

    function drawShape(item, event) {
        const point = pointFrom(event);
        if (item.kind === 'room') {
            item.x = Math.min(drag.start.x, point.x);
            item.y = Math.min(drag.start.y, point.y);
            item.width = Math.abs(point.x - drag.start.x);
            item.height = Math.abs(point.y - drag.start.y);
            return;
        }
        let x2 = point.x;
        let y2 = point.y;
        if (event.shiftKey) {
            if (Math.abs(x2 - item.x) > Math.abs(y2 - item.y)) {
                y2 = item.y;
            } else {
                x2 = item.x;
            }
        }
        item.x2 = x2;
        item.y2 = y2;
    }

    function moveItem(item, event) {
        const raw = view.toPoint(event);
        const origin = drag.origin;
        const box = bounds(origin);
        let dx = snap(origin.x + raw.x - drag.start.x) - origin.x;
        let dy = snap(origin.y + raw.y - drag.start.y) - origin.y;
        dx = clamp(dx, -box.minX, config.width - box.maxX);
        dy = clamp(dy, -box.minY, config.height - box.maxY);
        item.x = origin.x + dx;
        item.y = origin.y + dy;
        if (item.kind === 'wall') {
            item.x2 = origin.x2 + dx;
            item.y2 = origin.y2 + dy;
        }
    }

    function resizeItem(item, event) {
        const point = pointFrom(event);
        const origin = drag.origin;
        if (item.kind === 'wall') {
            const fixed = drag.handle === 'a' ? { x: item.x2, y: item.y2 } : { x: item.x, y: item.y };
            let x = point.x;
            let y = point.y;
            if (event.shiftKey) {
                if (Math.abs(x - fixed.x) > Math.abs(y - fixed.y)) {
                    y = fixed.y;
                } else {
                    x = fixed.x;
                }
            }
            if (drag.handle === 'a') {
                item.x = x;
                item.y = y;
            } else {
                item.x2 = x;
                item.y2 = y;
            }
            return;
        }
        let left = origin.x;
        let right = origin.x + origin.width;
        let top = origin.y;
        let bottom = origin.y + origin.height;
        if (drag.handle.includes('l')) {
            left = point.x;
        }
        if (drag.handle.includes('r')) {
            right = point.x;
        }
        if (drag.handle.includes('t')) {
            top = point.y;
        }
        if (drag.handle.includes('b')) {
            bottom = point.y;
        }
        item.x = Math.min(left, right);
        item.width = Math.abs(right - left);
        item.y = Math.min(top, bottom);
        item.height = Math.abs(bottom - top);
    }

    function tooSmall(item) {
        if (item.kind === 'room') {
            return item.width < gridStep || item.height < gridStep;
        }
        return Math.hypot(item.x2 - item.x, item.y2 - item.y) < gridStep;
    }

    function deleteSelected() {
        if (selected === null) {
            return;
        }
        begin();
        elements.splice(selected, 1);
        selected = null;
        commit();
        render();
    }

    function finish() {
        if (!drag) {
            return;
        }
        if (drag.type === 'draw' && selected !== null && tooSmall(elements[selected])) {
            elements.pop();
            selected = null;
        }
        if (drag.type !== 'pan') {
            commit();
        }
        drag = null;
        render();
    }

    svg.addEventListener('pointerdown', event => {
        if (event.button !== 0 && event.button !== 1) {
            return;
        }
        if (event.button === 1 || spaceDown) {
            event.preventDefault();
            startPan(event);
            svg.setPointerCapture(event.pointerId);
            return;
        }

        const handle = event.target.getAttribute('data-handle');
        const hit = event.target.closest('[data-index]');
        const raw = view.toPoint(event);
        const point = pointFrom(event);

        if (tool === 'select') {
            if (handle && selected !== null) {
                begin();
                drag = { type: 'resize', handle: handle, origin: Object.assign({}, elements[selected]) };
            } else if (hit) {
                selected = Number(hit.getAttribute('data-index'));
                begin();
                drag = { type: 'move', start: raw, origin: Object.assign({}, elements[selected]) };
            } else {
                selected = null;
                startPan(event);
            }
        } else if (tool === 'room' || tool === 'wall') {
            begin();
            elements.push(newElement(tool, point.x, point.y));
            selected = elements.length - 1;
            drag = { type: 'draw', start: point };
        } else if (tool === 'marker') {
            begin();
            const marker = newElement('marker', point.x, point.y);
            marker.icon = newIcon.value;
            elements.push(marker);
            selected = elements.length - 1;
            commit();
            setTool('select');
        } else if (tool === 'text') {
            begin();
            elements.push(newElement('text', point.x, point.y));
            selected = elements.length - 1;
            commit();
            setTool('select');
            render();
            setTimeout(() => {
                labelInput.focus({ preventScroll: true });
                labelInput.select();
            }, 0);
            return;
        }

        if (drag) {
            svg.setPointerCapture(event.pointerId);
        }
        render();
    });

    svg.addEventListener('pointermove', event => {
        if (!drag) {
            return;
        }
        if (drag.type === 'pan') {
            const unit = view.unit();
            view.panBy((event.clientX - drag.x) * unit, (event.clientY - drag.y) * unit);
            drag.x = event.clientX;
            drag.y = event.clientY;
            drawHandles();
            return;
        }
        const item = elements[selected];
        if (drag.type === 'draw') {
            drawShape(item, event);
        } else if (drag.type === 'move') {
            moveItem(item, event);
        } else if (drag.type === 'resize') {
            resizeItem(item, event);
        }
        render();
    });

    svg.addEventListener('pointerup', finish);
    svg.addEventListener('pointercancel', finish);

    svg.addEventListener('wheel', event => {
        event.preventDefault();
        const point = view.toPoint(event);
        view.zoom(event.deltaY < 0 ? 1.15 : 1 / 1.15, point.x, point.y);
        drawHandles();
    }, { passive: false });

    function zoomBy(factor) {
        const state = view.state;
        view.zoom(factor, state.x + state.w / 2, state.y + state.h / 2);
        drawHandles();
    }

    document.getElementById('zoom-in').addEventListener('click', () => zoomBy(1.25));
    document.getElementById('zoom-out').addEventListener('click', () => zoomBy(0.8));
    document.getElementById('zoom-reset').addEventListener('click', () => {
        view.reset();
        drawHandles();
    });

    toolButtons.forEach(button => {
        button.addEventListener('click', () => setTool(button.dataset.tool));
    });

    undoButton.addEventListener('click', undo);
    redoButton.addEventListener('click', redo);
    deleteButton.addEventListener('click', deleteSelected);

    snapBox.addEventListener('change', () => {
        gridRect.setAttribute('visibility', snapBox.checked ? 'visible' : 'hidden');
    });

    labelInput.addEventListener('focus', begin);
    labelInput.addEventListener('input', () => {
        if (selected !== null) {
            elements[selected].label = labelInput.value;
            render();
        }
    });
    labelInput.addEventListener('change', () => {
        commit();
        render();
    });

    stationSelect.addEventListener('change', () => {
        if (selected === null) {
            return;
        }
        begin();
        elements[selected].station_id = stationSelect.value ? Number(stationSelect.value) : null;
        commit();
        render();
    });

    iconSelect.addEventListener('change', () => {
        if (selected === null) {
            return;
        }
        begin();
        elements[selected].icon = iconSelect.value;
        commit();
        render();
    });

    document.addEventListener('keydown', event => {
        const tag = document.activeElement ? document.activeElement.tagName : '';
        const typing = tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA';
        if (typing && event.key !== 'Escape') {
            return;
        }
        const key = event.key.toLowerCase();
        if (event.code === 'Space') {
            spaceDown = true;
            event.preventDefault();
        } else if ((event.ctrlKey || event.metaKey) && key === 'z') {
            event.preventDefault();
            if (event.shiftKey) {
                redo();
            } else {
                undo();
            }
        } else if ((event.ctrlKey || event.metaKey) && key === 'y') {
            event.preventDefault();
            redo();
        } else if (event.key === 'Delete' || event.key === 'Backspace') {
            event.preventDefault();
            deleteSelected();
        } else if (event.key === 'Escape') {
            if (typing) {
                document.activeElement.blur();
            }
            selected = null;
            setTool('select');
            render();
        } else if (shortcuts[key] && !event.ctrlKey && !event.metaKey) {
            setTool(shortcuts[key]);
        }
    });

    document.addEventListener('keyup', event => {
        if (event.code === 'Space') {
            spaceDown = false;
        }
    });

    saveButton.addEventListener('click', () => {
        statusText.textContent = 'Ukládám...';
        fetch(config.saveUrl, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrfToken
            },
            body: JSON.stringify({ elements: elements })
        })
            .then(response => response.json())
            .then(data => {
                if (data.ok) {
                    dirty = false;
                    statusText.textContent = 'Uloženo.';
                } else {
                    statusText.textContent = data.error || 'Uložení se nezdařilo.';
                }
            })
            .catch(() => {
                statusText.textContent = 'Uložení se nezdařilo.';
            });
    });

    window.addEventListener('beforeunload', event => {
        if (dirty) {
            event.preventDefault();
            event.returnValue = '';
        }
    });

    const defs = SchoolMap.create(svg, 'defs');
    const pattern = SchoolMap.create(defs, 'pattern', {
        id: 'grid-pattern',
        width: gridStep,
        height: gridStep,
        patternUnits: 'userSpaceOnUse'
    });
    SchoolMap.create(pattern, 'path', {
        d: 'M ' + gridStep + ' 0 L 0 0 L 0 ' + gridStep,
        fill: 'none',
        stroke: '#9CA3AF',
        'stroke-width': 0.5
    });
    gridRect.setAttribute('fill', 'url(#grid-pattern)');

    setTool('select');
    render();
})();
"""Arayüzün klavyeyle konuşan yarısı. GTK'ya bağlı değildir: yanıtlar, verilen post fonksiyonuyla ana iş parçacığına gönderilir."""
import queue
import threading
import time

import fgg_hid as core


def dks_spans(points, links):
    """4 nokta ve aralarındaki 3 bağ -> [(başlangıç, bitiş), ...]. Bağlı noktalar tek bir basılı tutmadır."""
    spans, start = [], None
    for i, on in enumerate(points, 1):
        if start is None and (on or i <= len(links) and links[i - 1]):
            start = i
        if start is not None and not (i <= len(links) and links[i - 1]):
            spans.append((start, i))
            start = None
    return spans


def dks_cells(spans):
    points, links = [0] * core.DKS_POINTS, [0] * (core.DKS_POINTS - 1)
    for start, end in spans:
        points[start - 1:end] = [1] * (end - start + 1)
        links[start - 1:end - 1] = [1] * (end - start)
    return points, links


def fit_travel(now, change, info, rt_step):
    """Değiştirilen travel değerini sınırlara ve adıma uydurur; ona bağlı değeri (press -> release) de döndürür."""
    step, (least, most) = info["step_mm"], info["actuation_range_mm"]

    def fit(mm, low, high, grid):
        n = max(-(-round(low / step) // round(grid / step)), min(round(high / step) // round(grid / step), round(mm / grid)))
        return round(n * grid, 4)

    out = dict(change)
    for name in ("rt_press", "rt_release"):
        if name in out:
            out[name] = fit(out[name], max(rt_step, info["rt_range_mm"][0]), info["rt_range_mm"][1], rt_step)
    for name in ("bottom_dead", "top_dead"):
        if name in out:
            out[name] = fit(out[name], 0, info["bottom_deadzone_max_mm"], step)
    if {"press", "release", "bottom_dead"} & out.keys():
        merged = now | out
        press = fit(merged["press"], least, most - merged["bottom_dead"], step)
        release = fit(merged["release"], least, press, step)
        out |= {name: value for name, value in (("press", press), ("release", release)) if name in out or value != now[name]}
    return out


class State:
    """Klavyeden okunmuş ayarlar ve üzerindeki bekleyen değişiklikler."""

    def __init__(self, kb):
        self.info = core.parse_device_info(kb.read(core.GET_DEVICE_INFO, 64))
        self.name, self.path = kb.name, kb.path.decode()
        self.draft = core.Draft(kb, self.info)
        self.profile = self.draft.read(core.GET_PROFILE, 1)[0] + 1
        self.names = core.slot_names(self.draft, self.info)
        self.slots = {name: slot for slot, name in self.names.items()}
        self.fn_locks = core.fn_locks(self.draft)

    def area(self, name):
        return core.read_area(self.draft, self.info, name)

    def edit(self, setter, *args, **kwargs):
        """Çekirdekteki bir set_* fonksiyonunu taslağa uygular; olmazsa nedenini döndürür, taslak değişmez."""
        before = dict(self.draft.data)
        try:
            setter(self.draft, self.info, *args, None, **kwargs)
        except core.ProtocolError as e:
            self.draft.data = before
            return str(e)
        return None

    def rt_step(self):
        return core.RT_STEP_MM.get(self.area("function")[core.PERFORMANCE_BYTE], 0.02)

    def travel(self, slot):
        size = self.info["travel_slot_bytes"]
        return core.parse_travel_slot(self.area("travel")[slot * size:(slot + 1) * size], self.info["step_mm"])

    def edit_travel(self, slots, change):
        before = dict(self.draft.data)
        for slot in slots:
            if error := self.edit(core.set_travel, self.names[slot], **fit_travel(self.travel(slot), change, self.info, self.rt_step())):
                self.draft.data = before
                return error
        return None

    def triplet(self, slot, layer="main"):
        return self.area(core.LAYERS[layer][0])[slot * 3:slot * 3 + 3]

    def default_triplet(self, slot, layer="main"):
        return self.draft.read(core.LAYERS[layer][1], self.info["keymap_bytes"])[slot * 3:slot * 3 + 3]

    def advanced(self):
        """[(slotlar, kayıt), ...]; tanınmayan bir alanda boş."""
        try:
            return [(slots, record) for _, record, slots in core.advanced_groups(self.area("keys"), self.area("advanced")).values()]
        except core.ProtocolError:
            return []

    def macros(self):
        return core.parse_macros(self.area("macros"))


class Backend:
    """Klavyeyle konuşan tek iş parçacığı. İşler sırayla çalışır; klavye her işte açılıp kapanır, arada CLI da kullanılabilir."""

    def __init__(self, post, opener=core.Keyboard, backups=None):
        self.post, self.opener, self.backups = post, opener, backups or core.backup_dir()
        self.jobs = queue.Queue()
        self.stop_measuring = threading.Event()
        self.thread = threading.Thread(target=self._run, name="klavye", daemon=True)
        self.thread.start()

    def close(self):
        """Ölçüm kipinden çıkar, bekleyen işleri bitirir."""
        self.stop_measuring.set()
        self.jobs.put(None)
        self.thread.join(10)

    def _run(self):
        while (item := self.jobs.get()) is not None:
            job, done = item
            try:
                with core.device_lock(), self.opener() as kb:
                    result, error = job(kb), None
            except (core.ProtocolError, OSError) as e:
                result, error = None, str(e)
            except SystemExit as e:                               # libhidapi bulunamadı
                result, error = None, str(e.code)
            except Exception as e:                                # beklenmeyen bir hata da iş parçacığını durdurmasın
                result, error = None, f"beklenmeyen hata: {e!r}"
            self.post(done, result, error)

    def submit(self, job, done):
        """job(kb) klavye iş parçacığında çalışır, sonra done(sonuç, hata) çağrılır."""
        self.jobs.put((job, done))

    def load(self, done):
        self.submit(State, done)

    def apply(self, state, done):
        self.submit(lambda kb: state.draft.apply(kb, state.info, self.backups), done)

    def set_profile(self, state, number, done):
        self.submit(lambda kb: core.set_profile(kb, state.info, str(number), self.backups), done)

    def restore(self, state, backup_id, done):
        self.submit(lambda kb: core.restore(kb, state.info, backup_id, self.backups), done)

    def measure(self, mode, meter, on_samples, on_end):
        """Canlı test ya da kalibrasyon başlatır, durduran fonksiyonu döndürür. on_end(hata) kip kapandıktan sonra gelir.

        Ölçümler liste hâlinde, en çok ekran yenileme hızında gönderilir; klavye saniyede binlercesini yollayabilir.
        """
        stop = self.stop_measuring = threading.Event()

        def job(kb):
            with kb.measuring(mode):
                samples, sent = [], 0.0
                while not stop.is_set():
                    if (event := kb.read_event(0.016)) and (sample := meter.feed(*event)):
                        samples.append(sample)
                    if samples and time.monotonic() - sent > 0.016:
                        self.post(on_samples, samples)
                        samples, sent = [], time.monotonic()
                if samples:
                    self.post(on_samples, samples)

        self.submit(job, lambda _, error: on_end(error))
        return stop.set

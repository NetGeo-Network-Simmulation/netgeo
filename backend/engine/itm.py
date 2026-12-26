"""Irregular Terrain Model (Longley-Rice), point-to-point: basic transmission loss over a terrain profile, 20 MHz - 20 GHz.

A Python port, made for NetGeo in December 2026, of the point-to-point part of the ITS Irregular Terrain Model v1.4 by the National
Telecommunications and Information Administration (NTIA), https://github.com/NTIA/itm (public domain in the United States, free to
use, change and redistribute elsewhere). It is changed from the original: another language, no area mode, errors raised as
``ValueError``, warnings left out. NTIA provides its software "as is", without warranty. The equation numbers in the original source refer
to "The ITS Irregular Terrain Model, version 1.2.2: the Algorithm" (Hufford) and NBS Technical Note 101.

A profile is a list of terrain heights (m) at equal steps from transmitter to receiver.
"""
from __future__ import annotations

import cmath
import math

CLIMATES = ("equatorial", "continental_subtropical", "maritime_subtropical", "desert", "continental_temperate",
            "maritime_temperate_land", "maritime_temperate_sea")
SINGLE_MESSAGE, ACCIDENTAL, MOBILE, BROADCAST = range(4)
_A0, _A9000, _THIRD, _SQRT2 = 6370e3, 9000e3, 1.0 / 3.0, math.sqrt(2.0)


def _dim(x: float, y: float) -> float:
    return x - y if x > y else 0.0


def _roughness(d: float, delta_h: float) -> float:
    return delta_h * (1.0 - 0.8 * math.exp(-d / 50e3))


def _sigma_h(delta_h: float) -> float:
    return 0.78 * delta_h * math.exp(-0.5 * delta_h ** 0.25)


def _fit(z: list[float], step: float, start: float, end: float) -> tuple[float, float]:
    """Heights at both ends of the straight line that fits the profile between two distances."""
    n = len(z) - 1
    i0, i1 = int(_dim(start / step, 0.0)), n - int(_dim(n, end / step))
    if i1 <= i0:
        i0, i1 = int(_dim(i0, 1.0)), n - int(_dim(n, i1 + 1.0))
    length = float(i1 - i0)
    mid = -0.5 * length
    mid_end = i1 + mid
    total, scaled = 0.5 * (z[i0] + z[i1]), 0.5 * (z[i0] - z[i1]) * mid
    for _ in range(2, int(length) + 1):
        i0 += 1
        mid += 1
        total += z[i0]
        scaled += z[i0] * mid
    total /= length
    scaled *= 12.0 / ((length * length + 2.0) * length)
    return total - scaled * mid_end, total + scaled * (n - mid_end)


def _delta_h(z: list[float], step: float, start: float, end: float) -> float:
    """Terrain irregularity: the spread between the 10 % highest and lowest points round the fitted line."""
    n_points, x0, x1 = len(z) - 1, start / step, end / step
    if x1 - x0 < 2.0:
        return 0.0
    p10 = min(max(4, int(0.1 * (x1 - x0 + 8.0))), 25)
    n = 10 * p10 - 5
    p90 = n - p10
    pitch, i = (x1 - x0) / (n - 1), int(x0)
    x0 -= i + 1.0
    s = []
    for _ in range(n):
        while x0 > 0.0 and i + 1 < n_points:
            x0 -= 1
            i += 1
        s.append(z[i + 1] + (z[i + 1] - z[i]) * x0)
        x0 += pitch
    a, b = _fit(s, 1.0, 0.0, n - 1)
    slope = (b - a) / (n - 1)
    off = sorted((v - (a + slope * k) for k, v in enumerate(s)), reverse=True)
    return (off[p10 - 1] - off[p90]) / (1.0 - 0.8 * math.exp(-(end - start) / 50e3))


def _horizons(z: list[float], step: float, a_e: float, h: tuple[float, float]) -> tuple[list[float], list[float]]:
    n = len(z) - 1
    d = n * step
    tx, rx = z[0] + h[0], z[-1] + h[1]
    theta, dist = [(rx - tx) / d - d / (2 * a_e), -(rx - tx) / d - d / (2 * a_e)], [d, d]
    for i in range(1, n):
        dt, dr = i * step, d - i * step
        t = (z[i] - tx) / dt - dt / (2 * a_e)
        r = -(rx - z[i]) / dr - dr / (2 * a_e)
        if t > theta[0]:
            theta[0], dist[0] = t, dt
        if r > theta[1]:
            theta[1], dist[1] = r, dr
    return theta, dist


def _geometry(z: list[float], step: float, a_e: float, h: tuple[float, float]) -> tuple[list[float], list[float], list[float], float]:
    d, theta_dist = (len(z) - 1) * step, _horizons(z, step, a_e, h)
    theta, hzn = theta_dist
    start, end = min(15.0 * h[0], 0.1 * hzn[0]), d - min(15.0 * h[1], 0.1 * hzn[1])
    delta_h = _delta_h(z, step, start, end)
    if hzn[0] + hzn[1] > 1.5 * d:   # line of sight
        fit = _fit(z, step, start, end)
        he = [h[0] + _dim(z[0], fit[0]), h[1] + _dim(z[-1], fit[1])]

        def reach() -> list[float]:
            return [math.sqrt(2.0 * v * a_e) * math.exp(-0.07 * math.sqrt(delta_h / max(v, 5.0))) for v in he]
        hzn = reach()
        if sum(hzn) <= d:
            q = (d / sum(hzn)) ** 2
            he = [v * q for v in he]
            hzn = reach()
        smooth = [math.sqrt(2.0 * v * a_e) for v in he]
        theta = [(0.65 * delta_h * (q / hzn[i] - 1.0) - 2.0 * he[i]) / q for i, q in enumerate(smooth)]
    else:
        he = [h[0] + _dim(z[0], _fit(z, step, start, 0.9 * hzn[0])[0]), h[1] + _dim(z[-1], _fit(z, step, d - 0.9 * hzn[1], end)[1])]
    return theta, hzn, he, delta_h


def _fresnel(v2: float) -> float:
    return 6.02 + 9.11 * math.sqrt(v2) - 1.27 * v2 if v2 < 5.76 else 12.953 + 10 * math.log10(v2)


def _height_gain(x: float, k: float) -> float:
    if x < 200.0:
        w = -math.log(k)
        if k < 1e-5 or x * w ** 3 > 5495.0:
            return 17.372 * math.log(x) - 117.0 if x > 1.0 else -117.0
        return 2.5e-5 * x ** 2 / k - 8.686 * w - 15.0
    out = 0.05751 * x - 4.343 * math.log(x)
    if x < 2000:
        w = 0.0134 * x * math.exp(-0.005 * x)
        out = (1.0 - w) * out + w * (17.372 * math.log(x) - 117.0)
    return out


def _h0(r: float, eta: float) -> float:
    def curve(j: int) -> float:
        return 10 * math.log10(1 + (25.0, 80.0, 177.0, 395.0, 705.0)[j] * r ** -4 + (24.0, 45.0, 68.0, 80.0, 105.0)[j] * r ** -2)
    eta = min(max(eta, 1.0), 5.0)
    i, q = int(eta), eta - int(eta)
    return (1.0 - q) * curve(i - 1) + q * curve(i) if q else curve(i - 1)


class _Path:
    """One path: what stays the same while the loss is worked out at several distances."""

    def __init__(self, theta: list[float], hzn: list[float], he: list[float], h: tuple[float, float], delta_h: float, a_e: float, n_s: float, f: float, z_g: complex):
        self.theta, self.hzn, self.he, self.h, self.delta_h, self.a_e, self.n_s, self.f, self.z_g = theta, hzn, he, h, delta_h, a_e, n_s, f, z_g
        self.smooth = sum(math.sqrt(2.0 * v * a_e) for v in he)
        self.reach = hzn[0] + hzn[1]
        self.theta_los = -max(theta[0] + theta[1], -self.reach / a_e)
        self.h0 = -1.0

    def diffraction(self, d: float) -> float:
        nlos, beyond = d / self.a_e - self.theta_los, d - self.reach
        knife = sum(_fresnel(0.0795775 * (self.f / 47.7) * nlos ** 2 * x * beyond / (beyond + x)) for x in self.hzn)
        # smooth earth, three radii (Vogler 1964)
        radius = [beyond / nlos, *(0.5 * x ** 2 / v for x, v in zip(self.hzn, self.he, strict=True))]
        km = [radius[0] * nlos / 1000.0, self.hzn[0] / 1000.0, self.hzn[1] / 1000.0]
        c0 = [(4.0 / 3.0 * _A0 / a) ** _THIRD for a in radius]
        k = [0.017778 * c * self.f ** -_THIRD / abs(self.z_g) for c in c0]
        x = [(1.607 - k[i]) * c0[i] ** 2 * self.f ** _THIRD * km[i] for i in range(3)]
        x[0] += x[1] + x[2]
        smooth = 0.05751 * x[0] - 10.0 * math.log10(x[0]) - _height_gain(x[1], k[1]) - _height_gain(x[2], k[2]) - 20.0
        clutter = min(15.0, 5 * math.log10(1.0 + 1e-5 * self.h[0] * self.h[1] * self.f * _sigma_h(_roughness(self.smooth, self.delta_h))))
        q = self.h[0] * self.h[1]
        qk = self.he[0] * self.he[1] - q
        q += 10.0   # point-to-point mode
        q = (math.sqrt(1.0 + qk / q) + (-self.theta_los * self.a_e + self.reach) / d) * min(_roughness(d, self.delta_h) * self.f / 47.7, 6283.2)
        w = 25.1 / (25.1 + math.sqrt(q))
        return w * smooth + (1.0 - w) * knife + clutter

    def line_of_sight(self, d: float, m_d: float, a_d0: float) -> float:
        wn, he = self.f / 47.7, self.he
        sin_psi = (he[0] + he[1]) / math.sqrt(d ** 2 + (he[0] + he[1]) ** 2)
        r_e = (sin_psi - self.z_g) / (sin_psi + self.z_g) * math.exp(-min(10.0, wn * _sigma_h(_roughness(d, self.delta_h)) * sin_psi))
        q = abs(r_e) ** 2
        if q < 0.25 or q < sin_psi:
            r_e *= math.sqrt(sin_psi / q)
        phase = wn * 2.0 * he[0] * he[1] / d
        if phase > math.pi / 2.0:
            phase = math.pi - (math.pi / 2.0) ** 2 / phase
        two_ray = -10 * math.log10(abs(cmath.exp(-1j * phase) + r_e) ** 2)
        w = 1 / (1 + self.f * self.delta_h / max(10e3, self.smooth))
        return w * two_ray + (1 - w) * (m_d * d + a_d0)

    def troposcatter(self, d: float) -> float:
        wn = self.f / 47.7
        if self.h0 > 15.0:
            h_0 = self.h0
        else:
            ad, rr = self.hzn[0] - self.hzn[1], self.he[1] / self.he[0]
            if ad < 0.0:
                ad, rr = -ad, 1.0 / rr
            theta = self.theta[0] + self.theta[1] + d / self.a_e
            r_1, r_2 = (2.0 * wn * theta * v for v in self.he)
            if r_1 < 0.2 and r_2 < 0.2:
                return 1001.0
            s = (d - ad) / (d + ad)
            q = min(max(0.1, rr / s), 10.0)
            s = max(0.1, s)
            cross = (d - ad) * (d + ad) * theta * 0.25 / d
            eta = (cross / 1.7556e3) * (1.0 + (0.031 - self.n_s * 2.32e-3 + self.n_s ** 2 * 5.67e-6) * math.exp(-min(1.7, cross / 8.0e3) ** 6))
            h_00 = (_h0(r_1, eta) + _h0(r_2, eta)) / 2
            h_0 = max(0.0, h_00 + min(h_00, 6.0 * (0.6 - math.log10(max(eta, 1.0))) * math.log10(s) * math.log10(q)))
            if eta < 1.0:
                h_0 = eta * h_0 + (1.0 - eta) * 10 * math.log10(((1.0 + _SQRT2 / r_1) * (1.0 + _SQRT2 / r_2)) ** 2 * (r_1 + r_2) / (r_1 + r_2 + 2 * _SQRT2))
            if h_0 > 15.0 and self.h0 >= 0.0:
                h_0 = self.h0
        self.h0 = h_0
        th = d / self.a_e - self.theta_los
        td = th * d
        a, b, c = (133.4, 0.332e-3, -10) if td <= 10e3 else (104.6, 0.212e-3, -2.5) if td <= 70e3 else (71.8, 0.157e-3, 5)
        return a + b * td + c * math.log10(td) + 10 * math.log10(wn * 47.7 * th ** 4) - 0.1 * (self.n_s - 301.0) * math.exp(-td / 40e3) + h_0

    def reference(self, d: float) -> float:
        """Attenuation over free space, median, before variability."""
        ds, dl, unit = self.smooth, self.reach, (self.a_e ** 2 / self.f) ** _THIRD
        d_3 = max(ds, dl + 5.0 * unit)
        d_4 = d_3 + 10.0 * unit
        a_3 = self.diffraction(d_3)
        m_d = (self.diffraction(d_4) - a_3) / (d_4 - d_3)
        a_d0 = a_3 - m_d * d_3
        if d < ds:
            a_s = ds * m_d + a_d0
            d_0 = 0.04 * self.f * self.he[0] * self.he[1]
            if a_d0 >= 0.0:
                d_0 = min(d_0, 0.5 * dl)
                d_1 = d_0 + 0.25 * (dl - d_0)
            else:
                d_1 = max(-a_d0 / m_d, 0.25 * dl)
            a_1 = self.line_of_sight(d_1, m_d, a_d0)
            k_1 = k_2 = 0.0
            fitted = False
            if d_0 < d_1:
                a_0, q = self.line_of_sight(d_0, m_d, a_d0), math.log(ds / d_0)
                k_2 = max(0.0, ((ds - d_0) * (a_1 - a_0) - (d_1 - d_0) * (a_s - a_0)) / ((ds - d_0) * math.log(d_1 / d_0) - (d_1 - d_0) * q))
                fitted = a_d0 > 0.0 or k_2 > 0.0
                if fitted:
                    k_1 = (a_s - a_0 - k_2 * q) / (ds - d_0)
                    if k_1 < 0.0:
                        k_1, k_2 = 0.0, _dim(a_s, a_0) / q
                        if k_2 == 0.0:
                            k_1 = m_d
            if not fitted:
                k_1, k_2 = _dim(a_s, a_1) / (ds - d_1), 0.0
                if k_1 == 0.0:
                    k_1 = m_d
            out = a_s - k_1 * ds - k_2 * math.log(ds) + k_1 * d + k_2 * math.log(d)
        else:
            d_5 = dl + 200e3
            a_6, a_5 = self.troposcatter(dl + 400e3), self.troposcatter(d_5)
            if a_5 < 1000.0:
                m_s = (a_6 - a_5) / 200e3
                d_x = max(ds, dl + 1.088 * unit * math.log(self.f), (a_5 - a_d0 - m_s * d_5) / (m_d - m_s))
                a_s0 = (m_d - m_s) * d_x + a_d0
            else:
                m_s, a_s0, d_x = m_d, a_d0, 10e6
            out = m_s * d + a_s0 if d > d_x else m_d * d + a_d0
        return max(out, 0.0)


def _z(q: float) -> float:
    """Inverse complementary normal distribution (Abramowitz & Stegun 26.2.23)."""
    t = math.sqrt(-2.0 * math.log(1.0 - q if q > 0.5 else q))
    z = t - ((0.010328 * t + 0.802853) * t + 2.515516) / (((0.001308 * t + 0.189269) * t + 1.432788) * t + 1.0)
    return -z if q > 0.5 else z


# one column per climate, in the order of CLIMATES
_MED = ((-9.67, -0.62, 1.26, -9.21, -0.62, -0.39, 3.15), (12.7, 9.19, 15.5, 9.05, 9.19, 2.86, 857.9),
        (144.9e3, 228.9e3, 262.6e3, 84.1e3, 228.9e3, 141.7e3, 2222e3), (190.3e3, 205.2e3, 185.2e3, 101.1e3, 205.2e3, 315.9e3, 164.8e3),
        (133.8e3, 143.6e3, 99.8e3, 98.6e3, 143.6e3, 167.4e3, 116.3e3))
_MINUS = ((2.13, 2.66, 6.11, 1.98, 2.68, 6.86, 8.51), (159.5, 7.67, 6.65, 13.11, 7.16, 10.38, 169.8),
          (762.2e3, 100.4e3, 138.2e3, 139.1e3, 93.7e3, 187.8e3, 609.8e3), (123.6e3, 172.5e3, 242.2e3, 132.7e3, 186.8e3, 169.6e3, 119.9e3),
          (94.5e3, 136.4e3, 178.6e3, 193.5e3, 133.5e3, 108.9e3, 106.6e3))
_PLUS = ((2.11, 6.87, 10.08, 3.68, 4.75, 8.58, 8.43), (102.3, 15.53, 9.60, 159.3, 8.12, 13.97, 8.19),
         (636.9e3, 138.7e3, 165.3e3, 464.4e3, 93.2e3, 216.0e3, 136.2e3), (134.8e3, 143.7e3, 225.7e3, 93.1e3, 135.9e3, 152.0e3, 188.5e3),
         (95.6e3, 98.6e3, 129.7e3, 94.2e3, 113.4e3, 122.7e3, 122.9e3))
_C_D, _Z_D = (1.224, 0.801, 1.380, 1.000, 1.224, 1.518, 1.518), (1.282, 2.161, 1.282, 20.0, 1.282, 1.282, 1.282)
_F_MINUS = ((1.0, 1.0, 1.0, 1.0, 0.92, 1.0, 1.0), (0.0, 0.0, 0.0, 0.0, 0.25, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0, 1.77, 0.0, 0.0))
_F_PLUS = ((1.0, 0.93, 1.0, 0.93, 0.93, 1.0, 1.0), (0.0, 0.31, 0.0, 0.19, 0.31, 0.0, 0.0), (0.0, 2.0, 0.0, 1.79, 2.0, 0.0, 0.0))


def _variability(p: _Path, d: float, a_ref: float, climate: int, mdvar: int, time: float, location: float, situation: float) -> float:
    def curve(table: tuple) -> float:
        c1, c2, x1, x2, x3 = (row[climate] for row in table)
        return (c1 + c2 / (1.0 + ((d_e - x2) / x3) ** 2)) * (d_e / x1) ** 2 / (1.0 + (d_e / x1) ** 2)

    def by_frequency(table: tuple) -> float:
        a, b, c = (row[climate] for row in table)
        return a + b / ((c * q) ** 2 + 1.0)
    z_t, z_l, z_s = _z(time / 100), _z(location / 100), _z(situation / 100)
    wn = p.f / 47.7
    d_ex = math.sqrt(2 * _A9000 * p.he[0]) + math.sqrt(2 * _A9000 * p.he[1]) + (575.7e12 / wn) ** _THIRD
    d_e = 130e3 * d / d_ex if d < d_ex else 130e3 + d - d_ex
    no_situation, mdvar = mdvar >= 20, mdvar % 20
    no_location, mode = mdvar >= 10, mdvar % 10
    sigma_s = 0.0 if no_situation else 5.0 + 3.0 * math.exp(-d_e / 100e3)
    if mode == SINGLE_MESSAGE:
        z_t = z_l = z_s
    elif mode == ACCIDENTAL:
        z_l = z_s
    elif mode == MOBILE:
        z_l = z_t
    rough = wn * _roughness(d, p.delta_h)
    sigma_l = 0.0 if no_location else 10.0 * rough / (rough + 13.0)
    y_l, q = sigma_l * z_l, math.log(0.133 * wn)
    plus = curve(_PLUS) * by_frequency(_F_PLUS)
    if z_t < 0.0:
        sigma_t = curve(_MINUS) * by_frequency(_F_MINUS)
    elif z_t <= _Z_D[climate]:
        sigma_t = plus
    else:
        sigma_t = _C_D[climate] * plus + (plus - _C_D[climate] * plus) * _Z_D[climate] / z_t
    y_t = sigma_t * z_t
    rest = sigma_s ** 2 + y_t ** 2 / (7.8 + z_s ** 2) + y_l ** 2 / (24.0 + z_s ** 2)
    if mode == SINGLE_MESSAGE:
        y_r, y_s = 0.0, math.sqrt(sigma_t ** 2 + sigma_l ** 2 + rest) * z_s
    elif mode == ACCIDENTAL:
        y_r, y_s = y_t, math.sqrt(sigma_l ** 2 + rest) * z_s
    elif mode == MOBILE:
        y_r, y_s = math.sqrt(sigma_t ** 2 + sigma_l ** 2) * z_t, math.sqrt(rest) * z_s
    else:
        y_r, y_s = y_t + y_l, math.sqrt(rest) * z_s
    out = a_ref - curve(_MED) - y_r - y_s
    return out * (29.0 - out) / (29.0 - 10.0 * out) if out < 0.0 else out


def path_loss_db(z: list[float], step_m: float, tx_height_m: float, rx_height_m: float, freq_mhz: float, *, climate: int = 0, n_0: float = 360.0,
                 vertical: bool = True, epsilon: float = 15.0, sigma: float = 0.005, mdvar: int = BROADCAST,
                 time: float = 50.0, location: float = 50.0, situation: float = 50.0) -> float:
    """Basic transmission loss (dB) that is not exceeded for ``time`` % of the time at ``location`` % of places in ``situation`` % of cases."""
    if len(z) < 3 or step_m <= 0:
        raise ValueError("the terrain profile needs at least three points")
    if not all(0.5 <= h <= 3000.0 for h in (tx_height_m, rx_height_m)):
        raise ValueError("ITM needs antenna heights of 0.5 to 3000 m")
    if not 20.0 <= freq_mhz <= 20000.0:
        raise ValueError("ITM covers 20 MHz to 20 GHz")
    if not 250.0 <= n_0 <= 400.0 or epsilon < 1 or sigma <= 0 or not 0 <= climate < len(CLIMATES):
        raise ValueError("ITM: refractivity must be 250 to 400 N-units, epsilon at least 1, sigma above 0 and the climate a known one")
    if not all(0.0 < v < 100.0 for v in (time, location, situation)):
        raise ValueError("ITM: time, location and situation are percentages between 0 and 100")
    n = len(z) - 1
    d, p10 = n * step_m, int(0.1 * n)
    middle = z[p10:n - p10 + 1]
    level = sum(middle) / len(middle)
    n_s = n_0 * math.exp(-level / 9460.0) if level else n_0
    if not 150.0 <= n_s <= 400.0:
        raise ValueError("ITM: the terrain is too high or too low for its atmosphere")
    a_e = 1.0 / (157e-9 * (1.0 - 0.04665 * math.exp(n_s / 179.3)))
    ep = complex(epsilon, 18000 * sigma / freq_mhz)
    z_g = cmath.sqrt(ep - 1.0) / (ep if vertical else 1.0)
    if z_g.real <= abs(z_g.imag):
        raise ValueError("ITM: this ground conducts too well at this frequency for the model")
    h = (tx_height_m, rx_height_m)
    theta, hzn, he, delta_h = _geometry(z, step_m, a_e, h)
    path = _Path(theta, hzn, he, h, delta_h, a_e, n_s, freq_mhz, z_g)
    free = 32.45 + 20.0 * math.log10(freq_mhz) + 20.0 * math.log10(d / 1000.0)
    return _variability(path, d, path.reference(d), climate, mdvar, time, location, situation) + free

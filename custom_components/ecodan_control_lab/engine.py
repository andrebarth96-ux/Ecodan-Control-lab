"""Read-only local Ecodan sample and event analysis; no HA dependency."""
import json
import math
import sqlite3
import zlib
from collections import deque
from contextlib import closing

PREFIX = 'sensor.ecodan_ashp_'
FIELDS = dict(hz='compressor_frequency', mode='system_operation_mode', defrost='defrost', dhw='dhw_running', flow='heater_flow_temperature', ret='heater_return_temperature', target='zone_2_flow_setpoint', target1='zone_1_flow_setpoint', buffer='mixing_tank_temperature', rate='flow_rate', outside='outside_temperature', heat='computed_heat_output_power', input='computed_input_power', cop='instant_cop', valve='mixing_valve_step', zone1='zone_1_flow_temperature', zone2='zone_2_flow_temperature', zr1='zone_1_return_temperature', zr2='zone_2_return_temperature', demand1='zone_1_working', demand2='zone_2_working', heating='heating_running', starts='compressor_start_quantity', hours='run_hours', discharge='discharge_temperature_th4', liquid='refrigerant_liquid_temperature_th3', suction='suction_pipe_temperature_th32', lev='valve_lev_a', fan='fan_1_speed', pump='primary_water_pump', pump3='water_pump_3', fault='fault_code', error='error_code', refr_fault='refrigerant_fault_code', wifi='bridge_wifi_signal')
IDS = {k:PREFIX+v for k,v in FIELDS.items()}
IDS['power']=''
IDS['bridge']=PREFIX+'bridge_status'
CORE=('hz','mode','defrost','dhw','flow','ret','target','buffer','rate')
CLEAR_DEF={'0','off','false','normal','not defrosting','not defrost','inactive','idle','aus','no defrost','not_defrosting','none'}
CLEAR_DHW={'0','off','false'}
HEATING={'heating','heizen'}
IDLE={'standby','idle','off','stop','stopped','pause','heating stopped','aus'}

def num(v):
    try:
        n=float(v)
        return n if math.isfinite(n) else None
    except (ValueError,TypeError): return None

def norm(v): return str(v).strip().lower() if v is not None else ''

def val(s,k):
    return s['v'].get(k) if k not in s['stale'] else None

def phase(s):
    if not s['valid']: return 'gap'
    mode=norm(val(s,'mode'))
    if norm(val(s,'defrost')) not in CLEAR_DEF or norm(val(s,'dhw')) not in CLEAR_DHW: return 'special'
    if any(norm(val(s,k)) not in ('','normal','0','off','no error') for k in ('fault','error','refr_fault')): return 'fault'
    if mode in HEATING: return 'heat'
    if mode in IDLE: return 'idle'
    return 'special'

def pack(x): return zlib.compress(json.dumps(x,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode(),3)
def unpack(x): return json.loads(zlib.decompress(x))

class Engine:
    def __init__(self,path,ids=None):
        self.ids=dict(IDS if ids is None else ids)
        self.path=path; self.ring=deque(); self.pending=[]; self.previous=None; self.last_cleanup=0; self.last_logged=0; self.last_quality=None; self.started=None; self.last_stable=0
        with closing(self.db()) as db, db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE IF NOT EXISTS samples(t REAL PRIMARY KEY, valid INTEGER NOT NULL, payload BLOB NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS stops(t REAL PRIMARY KEY, kind TEXT NOT NULL, payload BLOB NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS stable(t REAL PRIMARY KEY, hz REAL NOT NULL, outside REAL)')
    def db(self): return sqlite3.connect(self.path,timeout=10)
    def process(self,s):
        t=s['t']; p=self.previous; new=[]
        contiguous=p is not None and 0<t-p['t']<=12
        if not contiguous: self.ring.clear(); self.started=None
        while self.ring and t-self.ring[0]['t']>310: self.ring.popleft()
        current=phase(s); previous=phase(p) if contiguous else 'gap'; hz=num(val(s,'hz')); oldhz=num(val(p,'hz')) if contiguous else None
        if current not in ('heat','idle') or not contiguous: self.started=None
        elif current=='heat' and hz is not None and hz>0 and oldhz==0 and previous in ('heat','idle'): self.started=t
        # Observe stop, require full valid heating window before and clean transition afterwards.
        if contiguous and previous=='heat' and oldhz is not None and oldhz>0 and hz==0:
            window=list(self.ring); complete=bool(window and p['t']-window[0]['t']>=285 and all(phase(x)=='heat' for x in window))
            start=window[0] if complete else None
            f=num(val(p,'flow')); tar=num(val(p,'target')); past=num(val(start,'flow')) if start else None
            event={'t':t,'hz':oldhz,'flow':f,'ret':num(val(p,'ret')),'target':tar,'buffer':num(val(p,'buffer')),'rate':num(val(p,'rate')),'outside':num(val(p,'outside')),'power':num(val(p,'power')),'rise':round(f-past,2) if f is not None and past is not None else None,'delta':round(f-tar,2) if f is not None and tar is not None else None,'run_s':round(t-self.started) if self.started is not None else None,'pre':window,'post':[],'reason':None if complete else 'insufficient_pre_history'}
            self.pending.append(event); self.started=None
        elif hz==0: self.started=None
        for e in self.pending[:]:
            e['post'].append(s)
            if not contiguous or current=='gap': e['reason']='data_gap'
            elif current=='fault': e['reason']='fault'
            elif current=='special' and e['reason'] not in ('data_gap','fault'): e['reason']='defrost_dhw_or_other_mode'
            if t-e['t']>=120:
                e['kind']='candidate' if e['reason'] is None else 'excluded'
                e['hint']='Primär-VL ≥ Z2-Soll +2 K; Zusammenhang prüfen' if e['kind']=='candidate' and e['delta'] is not None and e['delta']>=2 else 'Keine eindeutige Temperaturindikation' if e['kind']=='candidate' else e['reason']
                new.append(e); self.pending.remove(e)
        self.ring.append(s); self.previous=s
        quality=s['quality']; log=s['online'] or quality!=self.last_quality or t-self.last_logged>=60
        with closing(self.db()) as db, db:
            if log:
                db.execute('INSERT OR REPLACE INTO samples VALUES(?,?,?)',(t,int(s['valid']),pack(s))); self.last_logged=t; self.last_quality=quality
            for e in new: db.execute('INSERT OR REPLACE INTO stops VALUES(?,?,?)',(e['t'],e['kind'],pack(e)))
            if t-self.last_cleanup>=3600:
                db.execute('DELETE FROM samples WHERE t<?',(t-7*86400,)); db.execute('DELETE FROM stops WHERE t<?',(t-30*86400,)); db.execute('DELETE FROM stable WHERE t<?',(t-7*86400,)); self.last_cleanup=t
        # Shadow mode is a hypothesis, never an actual actuator or validated prediction.
        stable=[x for x in self.ring if t-x['t']<=60]
        long=[x for x in self.ring if t-x['t']<=300]
        freqs=[num(val(x,'hz')) for x in stable]
        f=num(val(s,'flow')); tar=num(val(s,'target')); oldf=num(val(long[0],'flow')) if long and t-long[0]['t']>=285 and all(phase(x)=='heat' for x in long) else None
        rise=round((f-oldf)*60/(t-long[0]['t']),3) if f is not None and oldf is not None else None
        stable_hz=round(sum(freqs)/len(freqs),1) if stable and t-stable[0]['t']>=55 and all(phase(x)=='heat' for x in stable) and all(x is not None and x>0 for x in freqs) and max(freqs)-min(freqs)<=2 else None
        if stable_hz is not None and rise is not None and t-self.last_stable>=60:
            with closing(self.db()) as db, db:
                db.execute('INSERT OR REPLACE INTO stable VALUES(?,?,?)',(t,stable_hz,num(val(s,'outside'))))
            self.last_stable=t
        shadow='Warten auf frische Daten' if current=='gap' else 'Originalregelung beobachten – Sonderbetrieb/Pause' if current!='heat' or not hz else 'Modulation beobachten – Referenz fehlt' if stable_hz is None else 'Stabiler Betrieb – keine Änderung' if rise is None or rise<=0.05 else 'Ansteigender Vorlauf – Wärmeabnahme prüfen'
        if stable_hz is not None and rise is not None and rise>0.1 and f is not None and tar is not None and f-tar>=2: shadow='Hypothese: Abschaltfenster untersuchen (keine Sollwertanhebung)'
        return dict(quality=quality,phase=current,stable_hz=stable_hz,rise_k_min=rise,delta_k=round(f-tar,2) if f is not None and tar is not None else None,shadow=shadow,pending=len(self.pending),run_s=round(t-self.started) if self.started is not None else None,new_events=len(new))
    def summary(self,t):
        with closing(self.db()) as db:
            count,valid,first,last=db.execute('SELECT count(*),coalesce(sum(valid),0),min(t),max(t) FROM samples WHERE t>=?',(t-86400,)).fetchone()
            counts=dict(db.execute('SELECT kind,count(*) FROM stops WHERE t>=? GROUP BY kind',(t-86400,)))
            freqs=[x[0] for x in db.execute('SELECT hz FROM stable WHERE t>=? ORDER BY hz',(t-7*86400,))]
            observed_low=freqs[int((len(freqs)-1)*0.1)] if len(freqs)>=30 else None
            events=[]
            for blob, in db.execute('SELECT payload FROM stops ORDER BY t DESC LIMIT 12'):
                e=unpack(blob); events.append({k:v for k,v in e.items() if k not in ('pre','post')})
        return dict(samples_24h=count,valid_24h=valid,first=first,last=last,candidates_24h=counts.get('candidate',0),excluded_24h=counts.get('excluded',0),events=events,stable_points_7d=len(freqs),observed_low_hz=observed_low)
    def export(self,now,hours):
        with closing(self.db()) as db:
            rows=[unpack(x[0]) for x in db.execute('SELECT payload FROM samples WHERE t>=? ORDER BY t LIMIT 4500',(now-hours*3600,))]
            events=[unpack(x[0]) for x in db.execute('SELECT payload FROM stops WHERE t>=? ORDER BY t LIMIT 100',(now-hours*3600,))]
        return {'schema':1,'fields':self.ids,'from':now-hours*3600,'to':now,'samples':rows,'events':events,'note':'5-second snapshots of HA values, not independent FTC measurements. stale fields are not valid. No commands were issued.'}

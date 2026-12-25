"""Controller process, capacity, persistence and HTTP tests; never creates rooms."""
import asyncio
import base64
import importlib.util
import json
import os
from pathlib import Path
import sys

from aiohttp.test_utils import TestClient, TestServer
import pytest

PATH = Path(__file__).resolve().parents[2] / "edge-node" / "openflux-manager" / "openflux_manager.py"
SPEC = importlib.util.spec_from_file_location("openflux_manager", PATH)
manager_module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = manager_module
SPEC.loader.exec_module(manager_module)
Manager, Unavailable = manager_module.Manager, manager_module.Unavailable


def rooms(number):
    return base64.urlsafe_b64encode(json.dumps([f"00000000-0000-0000-0000-{number:012d}"]).encode()).decode().rstrip("=")


class Process:
    def __init__(self, number, event):
        self.pid=700000+number
        self.returncode=None
        self.stdout=asyncio.StreamReader()
        self.stdout.feed_data(json.dumps(event).encode()+b"\n")
        self.stopped=asyncio.Event()
    def terminate(self):
        if self.returncode is None:
            self.returncode=0
            self.stdout.feed_eof()
            self.stopped.set()
    kill=terminate
    async def wait(self):
        await self.stopped.wait()
        return self.returncode


@pytest.fixture
def factory(tmp_path, monkeypatch):
    class Factory:
        def __init__(self): self.processes=[]; self.calls=[]; self.event=None
        async def spawn(self,*args,**kwargs):
            self.calls.append((args,kwargs))
            number=len(self.processes)+1
            process=Process(number,self.event or {"ready":True,"rooms_url":rooms(number)})
            self.processes.append(process)
            await asyncio.sleep(0)
            return process
    result=Factory()
    def killpg(pid,signal):
        next(process for process in result.processes if process.pid==pid).terminate()
    monkeypatch.setattr(manager_module.os,"killpg",killpg,raising=False)
    return result


def body(number=1,expiry=2000):
    return {"device_id":f"{number:064x}","owner_id":f"{number+100:064x}","session_id":f"{number+200:064x}","expires_at":expiry}


def test_isolation_reuse_renewal_capacity_and_revoke(tmp_path,factory):
    async def scenario():
        now=[1000]
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:now[0],spawn=factory.spawn)
        await manager.start()
        first=await manager.lease(body(1))
        await manager.confirm({key:body(1)[key] for key in ("device_id","owner_id","session_id")})
        second=await manager.lease(body(2))
        await manager.confirm({key:body(2)[key] for key in ("device_id","owner_id","session_id")})
        assert all(first[key]!=second[key] for key in ("secret","context"))
        assert first["transports"][0]["url"]!=second["transports"][0]["url"]
        with pytest.raises(Unavailable): await manager.lease(body(3))
        now[0]=1100
        renewed=await manager.lease(body(1,2500))
        assert renewed["secret"]==first["secret"] and renewed["context"]==first["context"]
        assert renewed["expires_at"]==2500 and len(factory.processes)==2
        await manager.confirm({key:body()[key] for key in ("device_id","owner_id","session_id")})
        assert await manager.revoke(owner_id=body(2)["owner_id"],session_id="f"*64)==0
        assert await manager.revoke(owner_id=body(2)["owner_id"],session_id=body(2)["session_id"])==1
        assert factory.processes[1].returncode==0
        assert not (tmp_path/(body(2)["device_id"]+".state.json")).exists()
        await manager.close()
    asyncio.run(scenario())


def test_concurrent_duplicate_request_spawns_one_worker(tmp_path,factory):
    async def scenario():
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:1000,spawn=factory.spawn)
        await manager.start()
        results=await asyncio.gather(*(manager.lease(body()) for _ in range(8)))
        assert len(factory.processes)==1 and all(result==results[0] for result in results)
        await manager.close()
    asyncio.run(scenario())


def test_duplicate_room_resources_refused_without_affecting_other_device(tmp_path,factory):
    async def scenario():
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:1000,spawn=factory.spawn)
        await manager.start()
        first=await manager.lease(body(1))
        factory.event={"ready":True,"rooms_url":first["transports"][0]["url"]}
        with pytest.raises(Unavailable): await manager.lease(body(2))
        assert set(manager.leases)=={body(1)["device_id"]}
        assert factory.processes[0].returncode is None and factory.processes[1].returncode==0
        await manager.close()
    asyncio.run(scenario())


def test_revoke_cancels_inflight_creation_and_reaps_worker(tmp_path,factory):
    async def scenario():
        started=asyncio.Event()
        async def slow_spawn(*args,**kwargs):
            process=await factory.spawn(*args,**kwargs)
            await process.stdout.readline()  # Hide readiness, emulating a slow carrier.
            started.set()
            return process
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:1000,spawn=slow_spawn)
        await manager.start()
        request=asyncio.create_task(manager.lease(body()))
        await started.wait()
        await asyncio.sleep(0)
        assert await manager.revoke(owner_id=body()["owner_id"])==1
        with pytest.raises(Unavailable): await request
        assert not manager.leases and factory.processes[0].returncode==0
        assert not list(tmp_path.glob("*.json"))
    asyncio.run(scenario())


def test_expiry_and_unconfirmed_reservation_sweep(tmp_path,factory):
    async def scenario():
        now=[1000]
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:now[0],spawn=factory.spawn)
        await manager.start()
        await manager.lease(body(1,1100))
        await manager.confirm({key:body()[key] for key in ("device_id","owner_id","session_id")})
        await manager.lease(body(2,2000))
        now[0]=1091
        await manager.sweep()
        assert set(manager.leases)=={body(1)["device_id"]}
        now[0]=1100
        await manager.sweep()
        assert not manager.leases and all(process.returncode==0 for process in factory.processes)
    asyncio.run(scenario())


def test_new_session_rotates_old_worker_and_cross_owner_rejected(tmp_path,factory):
    async def scenario():
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:1000,spawn=factory.spawn)
        await manager.start()
        first=await manager.lease(body())
        changed={**body(),"session_id":"e"*64}
        second=await manager.lease(changed)
        assert first["secret"]!=second["secret"] and factory.processes[0].returncode==0
        with pytest.raises(Unavailable): await manager.lease({**changed,"owner_id":"a"*64})
        await manager.close()
    asyncio.run(scenario())


@pytest.mark.parametrize("damage", ["shell", "bool_expiry", "too_long", "past", "extra", "non_dict"])
def test_invalid_controller_input_cannot_spawn(tmp_path,factory,damage):
    async def scenario():
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:1000,spawn=factory.spawn)
        await manager.start()
        data=body()
        if damage=="shell": data["device_id"]="../$(id);whoami"
        elif damage=="bool_expiry": data["expires_at"]=True
        elif damage=="too_long": data["expires_at"]=10000
        elif damage=="past": data["expires_at"]=1
        elif damage=="extra": data["command"]="sh"
        else: data=[]
        with pytest.raises(ValueError): await manager.lease(data)
        assert not factory.calls
    asyncio.run(scenario())


@pytest.mark.parametrize("event", [{"ready":True,"rooms_url":"https://attacker.example/"},
                                   {"ready":True,"rooms_url":"x"*2048},
                                   {"ready":False,"rooms_url":rooms(1)},
                                   {"ready":True,"rooms_url":rooms(1),"secret":"should never pass"}])
def test_bad_ready_event_kills_worker_and_removes_state(tmp_path,factory,event):
    async def scenario():
        factory.event=event
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:1000,spawn=factory.spawn)
        await manager.start()
        with pytest.raises(Unavailable): await manager.lease(body())
        assert not manager.leases and factory.processes[0].returncode==0
        assert not list(tmp_path.glob("*.json"))
    asyncio.run(scenario())


def test_restart_preserves_key_rooms_but_waits_for_auth(tmp_path,factory):
    async def scenario():
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:1000,spawn=factory.spawn)
        await manager.start()
        first=await manager.lease(body())
        await manager.confirm({key:body()[key] for key in ("device_id","owner_id","session_id")})
        await manager.close()
        restored=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:1000,spawn=factory.spawn)
        await restored.start()
        assert len(factory.processes)==1 and restored.leases[body()["device_id"]].process is None
        # Simulate helper returning the existing packed rooms from its config.
        factory.event={"ready":True,"rooms_url":first["transports"][0]["url"]}
        second=await restored.lease(body())
        assert second==first
        args,kwargs=factory.calls[-1]
        assert args[1]=="--config" and "shell" not in kwargs
        assert "OPENFLUX_MANAGER_TOKEN" not in kwargs["env"]
        if os.name=="posix": assert (tmp_path/(body()["device_id"]+".state.json")).stat().st_mode & 0o777==0o600
        await restored.close()
    asyncio.run(scenario())


def test_http_auth_and_metadata_never_exposes_credentials(tmp_path,factory):
    async def scenario():
        manager=Manager(tmp_path,str(tmp_path/"helper"),clock=lambda:1000,spawn=factory.spawn)
        async with TestClient(TestServer(manager_module.create_app(manager,"t"*43))) as client:
            denied=await client.post("/internal/openflux/v1/lease",json=body())
            assert denied.status==401 and not factory.calls
            headers={"Authorization":"Bearer "+"t"*43}
            issued=await client.post("/internal/openflux/v1/lease",json=body(),headers=headers)
            assert issued.status==200
            listed=await client.get("/internal/openflux/v1/leases",headers=headers)
            text=await listed.text()
            assert "secret" not in text and "context" not in text and "transports" not in text
            revoked=await client.post("/internal/openflux/v1/revoke",json={"owner_id":body()["owner_id"]},headers=headers)
            assert (await revoked.json())["revoked"]==1
    asyncio.run(scenario())

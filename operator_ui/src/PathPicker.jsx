import React, {useEffect, useId, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {FolderOpenOutlined, FileTextOutlined} from '@ant-design/icons';

async function browse({path,kind,suffix,search,offset=0}, remote, password, signal) {
 if(remote&&(!remote.host||!remote.user||!remote.port))throw new Error('请先填写服务器地址、用户名和 SSH 端口');
 const response=remote
  ? await fetch('/api/filesystem/remote',{
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({remote,path,kind,search,offset,...(password?{ssh_password:password}:{})}),signal,
   })
  : await fetch('/api/filesystem?'+new URLSearchParams({path,kind,suffix,search,offset:String(offset)}),{signal});
 const data=await response.json();
 if(!response.ok)throw new Error(data.error||(remote?'无法读取远程目录':'无法读取本机目录'));
 return data;
}

export default function PathPicker({id,label,value='',onChange,disabled=false,readOnly=false,kind='directory',suffix='',placeholder,remote,sshPassword=''}) {
 const popupId=useId(),anchor=useRef(null),popup=useRef(null),trigger=useRef(null),searchInput=useRef(null),requestId=useRef(0);
 const [open,setOpen]=useState(false),[path,setPath]=useState('/'),[data,setData]=useState(null),[search,setSearch]=useState(''),[selected,setSelected]=useState(null),[error,setError]=useState(''),[loading,setLoading]=useState(false),[position,setPosition]=useState({});
 const blocked=disabled||readOnly;
 const host=remote?.host?.trim(),user=remote?.user?.trim(),port=remote?.port;
 const isRemote=Boolean(remote);
 function close(){setOpen(false);trigger.current?.focus()}
 const canConfirm=selected?.kind===kind&&!blocked;
 function navigate(next){setPath(next);setSearch('');setSelected(null);searchInput.current?.focus()}
 function confirm(){if(canConfirm){onChange(selected.path);close()}}
 function toggle(){
  if(open){close();return}
  setPath('/');setSearch('');setSelected(null);setData(null);setError('');setOpen(true);
 }
 useEffect(()=>{if(blocked)setOpen(false)},[blocked]);
 useEffect(()=>{
  if(!open)return;
  const controller=new AbortController();requestId.current++;setLoading(true);setError('');setData(null);setSelected(null);
  const connection=isRemote?{host,user,port}:undefined;
  const timer=setTimeout(()=>browse({path,kind,suffix,search},connection,sshPassword,controller.signal)
   .then(setData).catch(e=>{if(e.name!=='AbortError')setError(e.message)})
   .finally(()=>{if(!controller.signal.aborted)setLoading(false)}),isRemote?280:120);
  return()=>{clearTimeout(timer);controller.abort();requestId.current++};
 },[open,path,kind,suffix,search,isRemote,host,user,port,sshPassword]);
 useEffect(()=>{
  if(!open)return;
  function place(){
   const rect=anchor.current.getBoundingClientRect(),width=Math.min(520,Math.max(rect.width,380),innerWidth-24);
   const below=innerHeight-rect.bottom-12,above=rect.top-12,up=below<265&&above>below;
   setPosition({width,left:Math.max(12,Math.min(rect.left,innerWidth-width-12)),maxHeight:Math.min(310,up?above:below),...(up?{bottom:innerHeight-rect.top+6}:{top:rect.bottom+6})});
  }
  function outside(e){if(!anchor.current?.contains(e.target)&&!popup.current?.contains(e.target))setOpen(false)}
  place();searchInput.current?.focus();
  window.addEventListener('resize',place);window.addEventListener('scroll',place,true);document.addEventListener('pointerdown',outside);
  return()=>{window.removeEventListener('resize',place);window.removeEventListener('scroll',place,true);document.removeEventListener('pointerdown',outside)};
 },[open]);
 async function more(){
  const current=requestId.current;
  setLoading(true);setError('');
  try{
   const next=await browse({path:data.path,kind,suffix,search,offset:data.next_offset},isRemote?{host,user,port}:undefined,sshPassword);
   if(current===requestId.current)setData(old=>({...next,entries:[...old.entries,...next.entries]}));
  }
  catch(e){if(current===requestId.current)setError(e.message)}finally{if(current===requestId.current)setLoading(false)}
 }
 function keydown(e){
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close()}
  if(e.key==='Tab'){
   const nodes=[...popup.current.querySelectorAll('button:not(:disabled),input:not(:disabled)')];
   if(e.shiftKey&&document.activeElement===nodes[0]){e.preventDefault();nodes.at(-1)?.focus()}
   if(!e.shiftKey&&document.activeElement===nodes.at(-1)){e.preventDefault();nodes[0]?.focus()}
  }
 }
 const currentDirectory=data?.path||path;
 const parentDirectory=data?.parent||currentDirectory.replace(/\/+$/,'').split('/').slice(0,-1).join('/')||'/';
 return <div className="path-picker" ref={anchor}>
  <div className={`path-input ${blocked?'is-disabled':''}`}>
   <input id={id} aria-label={label} value={value} disabled={disabled} readOnly={readOnly} placeholder={placeholder||(isRemote?'选择远程路径':'选择本机路径')} title={value} onChange={e=>onChange(e.target.value)}/>
   <button type="button" ref={trigger} className="path-toggle" aria-label={`选择${label}`} aria-expanded={open} aria-controls={open?popupId:undefined} aria-haspopup="dialog" disabled={blocked} onClick={toggle}><FolderOpenOutlined aria-hidden="true"/></button>
  </div>
  {open&&createPortal(<section id={popupId} ref={popup} className="path-popover" role="dialog" aria-label={`选择${label}`} style={position} onKeyDown={keydown}>
   <div className="path-filter">
    <input ref={searchInput} aria-label="筛选文件和文件夹" placeholder="筛选当前目录…" value={search} onChange={e=>setSearch(e.target.value)}/>
    <button type="button" className="btn primary path-confirm" disabled={!canConfirm} onClick={confirm}>确定</button>
   </div>
   <div className="path-entries" aria-label={isRemote?'远程文件列表':'本机文件列表'} aria-busy={loading} key={data?.path||path}>
    {currentDirectory&&currentDirectory!==parentDirectory&&<button type="button" className="path-entry path-parent" title={currentDirectory} onClick={()=>navigate(parentDirectory)}>上一级</button>}
    {data?.entries.map(item=>{
     const folder=item.kind==='directory';
     return <button type="button" key={item.path} className="path-entry path-entry-row" title={item.path}
      aria-pressed={selected?.path===item.path} onClick={()=>setSelected(item)}
      onDoubleClick={folder?()=>navigate(item.path):undefined}
      onKeyDown={folder?event=>{if(event.key==='Enter'){event.preventDefault();navigate(item.path)}}:undefined}>
      {folder?<FolderOpenOutlined aria-hidden="true"/>:<FileTextOutlined aria-hidden="true"/>}<span>{item.name}</span>
     </button>;
    })}
    {error&&<p className="path-error" role="alert">{error}</p>}
    {loading&&<p className="path-empty" role="status">正在读取…</p>}
    {!loading&&data&&!data.entries.length&&<p className="path-empty">{search?'没有匹配的文件或文件夹':'此目录没有可选项目'}</p>}
    {data?.next_offset!=null&&<button type="button" className="path-more" disabled={loading} onClick={more}>加载更多（{data.entries.length} / {data.total}）</button>}
   </div>
  </section>,document.body)}
 </div>;
}

import {ApiClient, el, button, field, input, select, badge, formatDate, formatTime, formatDateTime, label} from './core.js';
import {renderAdmin} from './admin.js';
import {renderBookings, renderNotifications, renderAccount, openBooking} from './bookings.js';

let dialogSequence = 0;

// The page and the API share the same origin; the backend serves as the ultimate authority for determining identity, resource permissions, and resolving conflicts related to timing or concurrency.
const TYPES = {
  STUDY_ROOM: ['Study rooms', 'room'], COMPUTER_LAB: ['Computer labs', 'computer'],
  GROUP_WORK: ['Group spaces', 'group'], SPECIALIST_EQUIPMENT: ['Specialist equipment', 'equipment'],
  ACADEMIC_SUPPORT: ['Academic support', 'book'], CLASSROOM: ['Classrooms', 'room'],
};
const PATHS = {
  grid: ['M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z'],
  calendar: ['M4 5h16v16H4z M4 10h16 M8 3v4 M16 3v4 M8 14h2 M14 14h2 M8 17h2'],
  clock: ['M12 8v5l3 2', 'circle'], room: ['M4 21V4l12-2v19 M2 21h20 M16 7h4v14 M11 12h1'],
  computer: ['M3 4h18v13H3z M8 21h8 M12 17v4'],
  group: ['M4 20v-2a5 5 0 0 1 10 0v2 M16 14a5 5 0 0 1 5 5v1 M6 7a3 3 0 1 0 6 0a3 3 0 1 0-6 0 M16 4a3 3 0 0 1 0 6'],
  equipment: ['M9 3h6 M10 3v6L4 19q-1 2 2 2h12q3 0 2-2l-6-10V3 M8 14h8'],
  book: ['M12 5q-5-3-10 0v15q5-3 10 0q5-3 10 0V5q-5-3-10 0v15'],
  bell: ['M5 17h14l-2-3V9a5 5 0 0 0-10 0v5z M10 21h4'],
  user: ['M5 21v-2a7 7 0 0 1 14 0v2 M8 6a4 4 0 1 0 8 0a4 4 0 1 0-8 0'],
  check: ['M5 12l4 4L19 6'], chart: ['M4 3v18h17 M8 16v-4 M13 16V7 M18 16V4'],
  log: ['M5 3h14v18H5z M8 7h8 M8 11h8 M8 15h5'],
  logout: ['M10 3H4v18h6 M10 12h11 M17 8l4 4-4 4'],
  search: ['M15 15l6 6 M3 9a6 6 0 1 0 12 0a6 6 0 1 0-12 0'],
  chevron: ['M9 5l7 7-7 7'], menu: ['M4 6h16 M4 12h16 M4 18h16'],
};
function icon(name, className='icon') {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  for (const [key, value] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':'1.7','stroke-linecap':'round','stroke-linejoin':'round',class:className,'aria-hidden':'true'})) svg.setAttribute(key,value);
  for (const d of PATHS[name] || PATHS.grid) {
    const part = document.createElementNS(svg.namespaceURI, d === 'circle' ? 'circle' : 'path');
    if (d === 'circle') {part.setAttribute('cx','12');part.setAttribute('cy','12');part.setAttribute('r','9');} else part.setAttribute('d',d);
    svg.append(part);
  }
  return svg;
}
function utcDay(seconds=Date.now()/1000) { return new Date(seconds*1000).toISOString().slice(0,10); }
function monday(date=utcDay()) {const d=new Date(`${date}T00:00:00Z`);d.setUTCDate(d.getUTCDate()-((d.getUTCDay()+6)%7));return d.getTime()/1000;}
function errorPanel(error,retry) {return el('div',{class:'panel empty error-state'},el('h3',{},'We couldn’t load this page'),el('p',{},error.message),button('Try again',retry,'btn btn-primary'));}

// "Today" applies only to the date header; the state of a cell is determined solely by its occupancy, permissions, and the current time.
export function calendarSlotState(slot, event, canBook, now) {
  const past=slot<=now;
  const colour=event ? (['reserved','occupied','unavailable'].includes(event.colour) ? event.colour : 'unavailable') : past ? 'past' : canBook ? 'free' : 'blocked';
  return {
    colour, past, disabled:!event&&(past||!canBook),
    label:event ? label(event.status) : past ? 'Past or already started' : canBook ? 'Available' : 'Not eligible',
  };
}

export function updateCalendarSlot(slotButton, slot, event, canBook, now) {
  const state=calendarSlotState(slot,event,canBook,now);
  const visibleLabel=event ? (event.owned?'Your booking':event.colour==='occupied'?'In use':event.colour==='unavailable'?'Pending':'Reserved') : state.colour==='free'?'+ Book':null;
  const description=`${visibleLabel?`${visibleLabel} — `:''}${formatDate(slot)}, ${formatTime(slot)} UTC: ${state.label}`;
  slotButton.className=`slot ${state.colour}`;
  slotButton.disabled=state.disabled;
  slotButton.setAttribute('aria-label',description);
  slotButton.title=description;
  return state;
}

export class CampusApp {
  constructor() {
    this.api=new ApiClient();this.root=document.querySelector('#app');this.route='resources';this.generation=0;
    this.resourceState={query:'',type:'',department:'',availableOnly:false,selected:null,week:monday(),offset:null,items:[]};
    this.api.onUnauthorized=()=>{this.api.resetSession();this.user=null;document.querySelectorAll('dialog').forEach(d=>d.close());this.showLogin('Your session has ended. Please sign in again.');};
    window.addEventListener('hashchange',()=>this.user && this.renderRoute());
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)this.calendarSync?.();});
    document.querySelector('.skip-link').addEventListener('click',event=>{event.preventDefault();const main=document.querySelector('#main-content');main?.focus();main?.scrollIntoView({block:'start'});});
  }
  async start() {
    try {const session=await this.api.get('/api/auth/me');this.user=session.user;this.api.setSession(session.csrf_token);await this.enter();}
    catch(error) {if(error.status===401 || error.code==='AUTH_REQUIRED') this.showLogin();else this.root.replaceChildren(errorPanel(error,()=>this.start()));}
  }
  toast(message,type='success') {const node=el('div',{class:`toast ${type}`},message);document.querySelector('#toasts').append(node);setTimeout(()=>node.remove(),6500);}
  beginBooking(resource, options={}) {openBooking(this,resource,options).catch(error=>this.toast(error.message,'error'));}
  passwordChanged(){this.api.resetSession();this.user=null;this.resourceState.selected=null;document.querySelectorAll('dialog').forEach(dialog=>dialog.close());this.showLogin('Password changed. Please sign in again with your new password.');}
  stopCalendarClock(){if(this.calendarTimer!=null)window.clearInterval(this.calendarTimer);this.calendarTimer=null;this.calendarSync=null;}
  showLogin(message='') {
    document.querySelectorAll('dialog[open]').forEach(dialog=>dialog.close());
    this.stopCalendarClock();this.generation++; this.root.replaceChildren();
    document.title='Sign in · Campus Booking';
    const identifier=input('identifier','','text',{required:true,autocomplete:'username',placeholder:'e.g. u1234567 or university email'});
    const password=input('password','','password',{required:true,autocomplete:'current-password',placeholder:'Enter your password'});
    const error=el('p',{class:'form-error',role:'alert'},message);
    const submit=el('button',{class:'btn btn-primary login-submit',type:'submit'},'Sign in');
    const show=button('Show',()=>{password.type=password.type==='password'?'text':'password';const visible=password.type==='text';show.textContent=visible?'Hide':'Show';show.setAttribute('aria-pressed',String(visible));show.setAttribute('aria-label',`${visible?'Hide':'Show'} password`);},'password-toggle');
    show.setAttribute('aria-label','Show password');show.setAttribute('aria-pressed','false');
    const form=el('form',{class:'login-form'},el('span',{class:'eyebrow'},'YOUR CAMPUS, CONNECTED'),el('h1',{},'A little space.\nA lot of possibility.'),el('p',{class:'muted'},'Sign in to find a space, plan your week and get things done.'),field('University username or email',identifier),field('Password',el('div',{class:'password-wrap'},password,show)),error,submit,el('p',{class:'login-note'},'Use the account provided by your campus administrator.'));
    show.setAttribute('aria-controls',password.id);
    form.addEventListener('submit',async e=>{
      e.preventDefault();submit.disabled=true;submit.textContent='Signing in…';error.textContent='';
      try {this.api.csrf=(await this.api.get('/api/auth/csrf')).csrf_token;const session=await this.api.write('/api/auth/login',{body:{identifier:identifier.value,password:password.value},idempotent:false});password.value='';this.user=session.user;this.api.setSession(session.csrf_token);await this.enter();}
      catch(err){error.textContent=err.message;}finally{submit.disabled=false;submit.textContent='Sign in';}
    });
    const art=el('section',{class:'login-art','aria-label':'Campus spaces illustration'},el('div',{class:'art-orbit orbit-one'}),el('div',{class:'art-orbit orbit-two'}),el('div',{class:'art-window'},el('div',{class:'art-window-bar'}),el('div',{class:'art-schedule'},...['Focus time','Team catch-up','Your next big idea'].map((t,i)=>el('div',{class:`art-event art-event-${i}`},icon(i===1?'group':'book'),el('span',{},t))))),el('div',{class:'art-caption'},el('span',{class:'eyebrow'},'MAKE ROOM FOR WHAT MATTERS'),el('h2',{},'Your space to focus.'),el('p',{},'Study rooms, shared spaces and specialist resources. All in one place.')));
    this.root.append(el('main',{class:'login-page',id:'main-content',tabindex:'-1'},el('section',{class:'login-left'},this.brand(),form,el('footer',{},'Campus Booking · All booking times are UTC')),art));
  }
  brand(){return el('a',{class:'brand',href:'#resources'},el('span',{class:'brand-symbol'},icon('room')),el('span',{},'campus',el('strong',{},'booking')));}
  async enter() {
    const userId=this.user?.user_id;const generation=this.generation;
    // Accounts using a temporary password are restricted to changing the password or logging out; they may not initiate requests for service categories prohibited by the server.
    const catalog=this.user.must_change_password ? {departments:[],programmes:[],resource_types:[]} : await this.api.get('/api/catalog');
    if(this.user?.user_id!==userId || generation!==this.generation)return;
    this.catalog=catalog;this.buildShell();await this.renderRoute();
  }
  buildShell(){
    const admin=this.user.role==='ADMIN';const passwordRequired=Boolean(this.user.must_change_password);
    this.sidebar=el('aside',{class:'sidebar',id:'main-navigation'},this.brand(),el('div',{class:'workspace-label'},'YOUR WORKSPACE'));
    const nav=el('nav',{'aria-label':'Main navigation'});
    const links=passwordRequired ? [['account','user','Change password']] : [['resources','grid','Explore spaces'],['bookings','calendar','My bookings'],['history','clock','Booking history'],['notifications','bell','Notifications']];
    if(admin&&!passwordRequired) links.push(['divider','','ADMINISTRATION'],['approvals','check','Approval requests'],['manage-resources','room','Manage resources'],['users','group','People'],['courses','book','Course catalogue'],['analytics','chart','Reports'],['no-shows','clock','Attendance'],['audit','log','Activity log']);
    for(const [route,symbol,name] of links) {
      if(route==='divider'){nav.append(el('div',{class:'workspace-label admin-label'},name));continue;}
      nav.append(el('a',{href:`#${route}`,class:'nav-link',dataset:{route}},icon(symbol),el('span',{},name)));
    }
    this.sidebar.append(nav,el('div',{class:'sidebar-bottom'},el('div',{class:'tip-card'},icon('book'),el('strong',{},'A good day starts with a plan.'),el('p',{},'Reserve up to 2 hours and make the most of your campus.')),el('a',{href:'#account',class:'profile-link'},el('span',{class:'avatar'},this.user.user_name.slice(0,1).toUpperCase()),el('span',{},el('strong',{},this.user.school_id),el('small',{},label(this.user.role))),icon('chevron'))));
    this.content=el('main',{id:'main-content',class:'main-content',tabindex:'-1'});
    this.breadcrumb=el('span',{class:'breadcrumb'},'Explore spaces');
    const menu=button('',()=>{const open=this.sidebar.classList.toggle('mobile-open');menu.setAttribute('aria-expanded',String(open));},'icon-button menu-button');menu.append(icon('menu'));menu.setAttribute('aria-label','Toggle navigation');menu.setAttribute('aria-expanded','false');menu.setAttribute('aria-controls','main-navigation');
    const logout=button('Sign out',async()=>{try{await this.api.write('/api/auth/logout',{body:{},idempotent:false});this.user=null;this.api.csrf='';this.resourceState.selected=null;this.showLogin();}catch(err){this.toast(err.message,'error');}},'btn btn-quiet');logout.prepend(icon('logout'));
    const top=el('header',{class:'topbar'},el('div',{class:'topbar-left'},menu,el('span',{class:'topbar-campus'},'Campus Booking'),el('span',{class:'breadcrumb-divider'},'/'),this.breadcrumb),el('div',{class:'topbar-right'},el('span',{class:'timezone-tag'},icon('clock'),'UTC +00:00'),...(!passwordRequired?[el('a',{class:'icon-button',href:'#notifications','aria-label':'Notifications'},icon('bell'))]:[]),logout));
    this.root.replaceChildren(el('div',{class:'app-shell'},this.sidebar,el('div',{class:'workspace'},top,this.content,el('footer',{class:'app-footer'},'Space to learn. Room to grow.',el('span',{},'All times shown in UTC')))));
  }
  navigate(route){if(this.user?.must_change_password)route='account';if(location.hash===`#${route}`)this.refresh();else location.hash=route;}
  async refresh(){return this.renderRoute();}
  async renderRoute(){
    document.querySelectorAll('dialog[open]').forEach(dialog=>dialog.close());
    this.stopCalendarClock();const route=this.user.must_change_password?'account':location.hash.slice(1)||'resources';
    if(this.user.must_change_password&&location.hash!=='#account')history.replaceState(null,'','#account');
    this.route=route;const generation=++this.generation;
    this.sidebar.classList.remove('mobile-open');document.querySelector('.menu-button')?.setAttribute('aria-expanded','false');
    this.sidebar.querySelectorAll('[data-route]').forEach(a=>{const active=a.dataset.route===route;a.classList.toggle('active',active);if(active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});
    const titles={resources:'Explore spaces',bookings:'My bookings',history:'Booking history',notifications:'Notifications',account:'My account',approvals:'Approval requests','manage-resources':'Manage resources',users:'People',courses:'Course catalogue',analytics:'Reports','no-shows':'Attendance',audit:'Activity log'};
    this.breadcrumb.textContent=this.user.must_change_password?'Change password':titles[route]||'Page not found';document.title=`${this.breadcrumb.textContent} · Campus Booking`;
    this.content.replaceChildren(el('div',{class:'loading',role:'status'},'Loading your workspace…'));
    try {
      if(route==='resources')await this.renderResources(generation);
      else if(route==='bookings'||route==='history')await renderBookings(this,route==='history');
      else if(route==='notifications')await renderNotifications(this);
      else if(route==='account')await renderAccount(this);
      else if(this.user.role==='ADMIN' && titles[route])await renderAdmin(this,route);
      else this.content.replaceChildren(el('div',{class:'panel empty'},el('h1',{},'This page is not available'),button('Explore spaces',()=>this.navigate('resources'),'btn btn-primary')));
    }catch(error){if(generation===this.generation && this.user)this.content.replaceChildren(errorPanel(error,()=>this.refresh()));}
    if(generation===this.generation&&this.user&&!document.querySelector('dialog[open]')){
      const heading=this.content.querySelector('h1');
      if(heading){heading.setAttribute('tabindex','-1');heading.focus({preventScroll:true});}
    }
  }
  dialog({title,content,onSubmit,submitLabel='Save changes',busyLabel='Saving…',className='',description=''}) {
    return new Promise(resolve=>{
      const previous=document.activeElement,id=`campus-dialog-${++dialogSequence}`;
      const dialog=el('dialog',{class:['app-dialog',className].filter(Boolean).join(' '),'aria-labelledby':`${id}-title`,'aria-describedby':description?`${id}-description`:null});let busy=false,success=false;
      const heading=el('h2',{id:`${id}-title`,tabindex:'-1'},title);
      const error=el('p',{class:'form-error',role:'alert',tabindex:'-1'});const close=button('×',()=>dialog.close(),'dialog-close');close.setAttribute('aria-label','Close dialog');
      const cancel=button(onSubmit?'Cancel':'Close',()=>dialog.close(),'btn');const submit=el('button',{class:'btn btn-primary',type:'submit'},submitLabel);
      const form=el('form',{},el('div',{class:'dialog-header'},heading,close),el('div',{class:'dialog-body'},...(description?[el('p',{id:`${id}-description`,class:'muted dialog-description'},description)]:[]),content,error),el('div',{class:'dialog-footer'},cancel,...(onSubmit?[submit]:[])));
      form.addEventListener('submit',async e=>{e.preventDefault();if(busy||!onSubmit)return;busy=true;error.textContent='';submit.disabled=close.disabled=cancel.disabled=true;submit.textContent=busyLabel;form.setAttribute('aria-busy','true');let focusTarget=null;
        try{await onSubmit(form);success=true;dialog.close();}catch(err){error.textContent=err.message+(err.code==='STALE_VERSION'?' Close this dialog and refresh before trying again.':'');focusTarget=err.focusTarget||error;}finally{busy=false;submit.disabled=close.disabled=cancel.disabled=false;submit.textContent=submitLabel;form.removeAttribute('aria-busy');}
        if(dialog.open&&focusTarget?.isConnected)focusTarget.focus();
      });
      dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault();});
      dialog.addEventListener('close',()=>{dialog.remove();if(previous?.isConnected)previous.focus();else document.querySelector('#main-content')?.focus();resolve(success);},{once:true});
      dialog.append(form);document.body.append(dialog);dialog.showModal();
      (content.querySelector('input:not([type="hidden"]):not(:disabled),select:not(:disabled),textarea:not(:disabled)')||heading).focus();
    });
  }
  async renderResources(generation){
    const state=this.resourceState;
    const heading=el('div',{class:'page-heading'},el('div',{},el('span',{class:'eyebrow'},'A SPACE FOR EVERY KIND OF DAY'),el('h1',{},'Find your space.'),el('p',{class:'muted'},'A quiet corner, a place to collaborate, or the tools for your next idea.')),el('div',{class:'date-tile'},el('span',{},new Intl.DateTimeFormat('en-GB',{weekday:'long',timeZone:'UTC'}).format(new Date())),el('strong',{},formatDate(Date.now()/1000))));
    const info=el('div',{class:'rules-strip'},el('span',{},icon('clock'),'09:00 – 21:00 UTC'),el('span',{},icon('calendar'),'15-minute slots'),el('span',{},icon('check'),'Up to 2 hours per booking'),el('span',{class:'rules-trailing'},'Plan a little. Achieve a lot.'));
    const search=input('q',state.query,'search',{placeholder:'Search spaces by name or code',maxlength:100,'aria-label':'Search spaces'});
    const type=select('type',[{value:'',label:'All resource types'},...this.catalog.resource_types.map(t=>({value:t,label:TYPES[t]?.[0]||label(t)}))],state.type);type.setAttribute('aria-label','Resource type');
    const dept=select('department',[{value:'',label:'All departments'},...this.catalog.departments.map(d=>({value:d.id,label:d.name}))],state.department);dept.setAttribute('aria-label','Department');
    const available=input('available','','checkbox');available.checked=state.availableOnly;
    const searchField=field('Search spaces',el('div',{class:'search-field'},icon('search'),search));searchField.classList.add('resource-search');
    const filters=el('form',{class:'resource-filters'},searchField,field('Resource type',type),field('Department',dept),el('label',{class:'checkbox-label'},available,'Eligible for me'),el('button',{type:'submit',class:'btn'},'Search'));
    const list=el('div',{class:'resource-list'});const listCount=el('span',{class:'muted',role:'status','aria-live':'polite','aria-atomic':'true'},'');
    const listPanel=el('section',{class:'resource-panel','aria-label':'Resources'},el('div',{class:'resource-panel-heading'},el('h2',{},'Campus spaces'),listCount),list);
    const calendar=el('section',{class:'calendar-panel panel','aria-label':'Weekly availability'});
    this.content.replaceChildren(heading,info,...(this.user.suspended_until>Date.now()/1000?[el('div',{class:'notice warning'},`Normal bookings are suspended until ${formatDateTime(this.user.suspended_until)}. Eligible special requests can still be submitted with evidence.`)]:[]),filters,el('div',{class:'explorer'},listPanel,calendar));
    const current=()=>generation===this.generation&&this.content.contains(list);
    let loadId=0,calendarId=0;
    const renderCalendar=async(focusControl=null)=>{
      this.stopCalendarClock();
      const id=++calendarId;calendar.replaceChildren(el('div',{class:'loading',role:'status'},'Loading availability…'));let resource=state.selected;
      if(!resource){calendar.replaceChildren(el('div',{class:'empty'},icon('calendar'),el('h3',{},'Choose a campus space'),el('p',{},'Select a resource to see its weekly availability.')));return;}
      const start=state.week;
      try{
        const data=await this.api.get('/api/calendar',{resource_id:resource.resource_id,start_at:start,end_at:start+7*86400});
        if(!current()||id!==calendarId)return;
        resource=data.resource;state.selected=resource;state.items=state.items.map(item=>item.resource_id===resource.resource_id?resource:item);renderList();
        const name=el('div',{},el('span',{class:'eyebrow'},TYPES[resource.type_code]?.[0]||label(resource.type_code)),el('h2',{},resource.resource_name),el('p',{class:'resource-subtitle'},resource.location||'Campus',el('span',{},' · '),`${resource.capacity} capacity`));
        const newBooking=button('+ New booking',()=>this.beginBooking(resource),'btn btn-primary');newBooking.disabled=!resource.can_book;
        const previous=button('‹',()=>{state.week-=7*86400;renderCalendar('previous');},'icon-button');previous.setAttribute('aria-label','Previous week');previous.dataset.calendarControl='previous';
        const next=button('›',()=>{state.week+=7*86400;renderCalendar('next');},'icon-button');next.setAttribute('aria-label','Next week');next.dataset.calendarControl='next';
        const today=button('Today',()=>{state.week=monday();renderCalendar('today');},'btn btn-small');today.dataset.calendarControl='today';
        const nav=el('div',{class:'calendar-controls'},el('div',{class:'week-controls'},previous,el('strong',{},`${formatDate(start)} – ${formatDate(start+6*86400)}`),next,today),el('span',{class:'calendar-timezone'},'WEEK VIEW · UTC'));
        const legend=el('div',{class:'calendar-legend'},...[['free','Available'],['reserved','Reserved'],['occupied','In use'],['unavailable','Pending approval'],['past','Past / already started'],...(!resource.can_book?[['blocked','Not eligible']]:[])].map(([c,t])=>el('span',{},el('i',{class:`legend-dot ${c}`,'aria-hidden':'true'}),t)));
        const clockNote=el('p',{class:'calendar-help'});
        const grid=el('div',{class:'week-grid',role:'group','aria-label':'Choose an available 15-minute start time'});
        const header=el('div',{class:'week-row week-header'},el('span',{class:'time-header'},'UTC'));
        const dayHeadings=[],slotEntries=[];
        for(let day=0;day<7;day++){
          const date=start+day*86400;
          const todayLabel=el('small',{class:'today-label'},'Today');
          const heading=el('div',{class:'day-heading'},el('span',{},new Intl.DateTimeFormat('en-GB',{weekday:'short',timeZone:'UTC'}).format(new Date(date*1000))),el('strong',{},new Date(date*1000).getUTCDate()),todayLabel);
          dayHeadings.push({date,heading,todayLabel});header.append(heading);
        }
        grid.append(header);
        for(let hour=9;hour<21;hour++){
          const row=el('div',{class:'week-row'},el('span',{class:'hour-label'},`${String(hour).padStart(2,'0')}:00`));
          for(let day=0;day<7;day++){
            const cell=el('div',{class:'hour-cell'});
            for(let quarter=0;quarter<4;quarter++){
              const slot=start+day*86400+hour*3600+quarter*900;const event=data.events.find(e=>e.start_at<slot+900&&e.end_at>slot);
              const slotButton=button('',()=>{
                // Recheck at activation: a slot may have started since the last clock tick.
                if(updateCalendarSlot(slotButton,slot,event,resource.can_book,Date.now()/1000).disabled)return;
                if(event){const b=event.booking;this.dialog({title:b?b.resource_name:'Reserved space',content:el('div',{class:'stack'},badge(event.status),el('p',{},`${formatDate(event.start_at)} · ${formatTime(event.start_at)} – ${formatTime(event.end_at)} UTC`),...(b?[el('p',{},b.booking_reason),button('View my bookings',()=>{document.querySelector('dialog')?.close();this.navigate('bookings');},'btn')]:[el('p',{class:'muted'},'This time is reserved. Choose an available slot.')]))});}
                else {let end=Math.min(slot+3600,start+day*86400+21*3600);const nextEvent=data.events.filter(e=>e.start_at>slot).sort((a,b)=>a.start_at-b.start_at)[0];if(nextEvent)end=Math.min(end,nextEvent.start_at);this.beginBooking(resource,{start_at:slot,end_at:end});}
              },'slot');
              slotEntries.push({slotButton,slot,event});
              if(event && (slot===event.start_at || quarter===0))slotButton.append(el('span',{},event.owned?'Your booking':event.colour==='occupied'?'In use':event.colour==='unavailable'?'Pending':'Reserved'));
              cell.append(slotButton);
            }row.append(cell);
          }grid.append(row);
        }
        const offers=data.takeover_offers?.length?el('div',{class:'takeover-panel'},el('h3',{},'Released time, ready for you'),el('p',{class:'muted'},'Take over a released booking. You will need to check in with your own ID card.'),...data.takeover_offers.map(offer=>button(`${formatDate(offer.start_at)} · ${formatTime(offer.start_at)} – ${formatTime(offer.end_at)}${offer.requires_special?' · Special request':''}`,()=>this.beginBooking(resource,{offer}),'btn'))):null;
        calendar.replaceChildren(el('div',{class:'calendar-title'},name,newBooking),...(resource.denial_reason?[el('div',{class:'notice'},resource.denial_reason)]:[]),...(data.occupied_now?[el('div',{class:'notice warning'},'This space is currently in use. The current occupant must check out before the next check-in.')]:[]),nav,legend,clockNote,el('div',{class:'calendar-scroll',tabindex:'0',role:'region','aria-label':'Weekly calendar. Scroll to view later hours or additional days.'},grid),el('div',{class:'calendar-footnote'},'Select an available slot to start a booking. Availability is checked again when you confirm.'),...(offers?[offers]:[]));
        this.calendarSync=()=>{
          if(!current()||id!==calendarId)return;
          const now=Date.now()/1000,dayToday=utcDay(now);
          for(const {slotButton,slot,event} of slotEntries)updateCalendarSlot(slotButton,slot,event,resource.can_book,now);
          for(const {date,heading,todayLabel} of dayHeadings){const isToday=utcDay(date)===dayToday;heading.classList.toggle('is-today',isToday);todayLabel.hidden=!isToday;if(isToday)heading.setAttribute('aria-current','date');else heading.removeAttribute('aria-current');}
          clockNote.textContent=`Current time: ${formatTime(now)} UTC. Grey slots have already started. ${resource.can_book?'White slots, including later today, can be selected.':'This resource is view only for your account.'}`;
        };
        this.calendarSync();this.calendarTimer=window.setInterval(()=>{if(!document.hidden)this.calendarSync?.();},15000);
        if(focusControl&&document.activeElement===document.body)calendar.querySelector(`[data-calendar-control="${focusControl}"]`)?.focus();
      }catch(error){if(current()&&id===calendarId)calendar.replaceChildren(errorPanel(error,renderCalendar));}
    };
    const renderList=()=>{
      const focusedResource=list.contains(document.activeElement)?document.activeElement.dataset.resourceId:null;
      list.replaceChildren();const shown=state.availableOnly?state.items.filter(r=>r.can_book):state.items;listCount.textContent=`${shown.length}${state.offset!==null?'+':''} spaces`;
      for(const resource of shown){const active=state.selected?.resource_id===resource.resource_id;const item=button('',()=>{state.selected=resource;renderList();renderCalendar();},`resource-card ${active?'selected':''}`);item.dataset.resourceId=String(resource.resource_id);item.setAttribute('aria-pressed',String(active));item.append(el('span',{class:`resource-type-icon type-${resource.type_code.toLowerCase()}`},icon(TYPES[resource.type_code]?.[1]||'room')),el('span',{class:'resource-card-body'},el('strong',{},resource.resource_name),el('span',{class:'resource-location'},resource.location||'Campus'),el('span',{class:'resource-card-meta'},`${resource.capacity} capacity`,el('span',{class:`resource-access ${resource.can_book?'eligible':'restricted'}`},resource.can_book?'Eligible':resource.resource_status!=='ACTIVE'?label(resource.resource_status):'View only'))));list.append(item);}
      if(!shown.length)list.append(el('div',{class:'empty'},el('h3',{},'No matching spaces'),el('p',{},'Try another type, department or search term.')));
      if(state.offset!==null)list.append(button('Load more spaces',()=>load(true),'btn load-more'));
      if(focusedResource)list.querySelector(`[data-resource-id="${focusedResource}"]`)?.focus({preventScroll:true});
    };
    const load=async(append=false)=>{
      const id=++loadId;if(!append)list.replaceChildren(el('div',{class:'loading'},'Finding campus spaces…'));
      try{const result=await this.api.get('/api/resources',{q:state.query,type_code:state.type,department_id:state.department,limit:50,offset:append?state.offset:0});if(!current()||id!==loadId)return;
        state.items=append?[...state.items,...result.items]:result.items;state.offset=result.next_offset;
        const candidates=state.availableOnly?state.items.filter(r=>r.can_book):state.items;
        state.selected=candidates.find(r=>r.resource_id===state.selected?.resource_id)||candidates.find(r=>r.can_book)||candidates[0]||null;
        renderList();await renderCalendar();
      }catch(error){if(current()&&id===loadId)list.replaceChildren(errorPanel(error,()=>load(append)));}
    };
    filters.addEventListener('submit',e=>{e.preventDefault();state.query=search.value.trim();state.type=type.value;state.department=dept.value;state.availableOnly=available.checked;load();});
    [type,dept,available].forEach(control=>control.addEventListener('change',()=>filters.requestSubmit()));
    await load();
  }
}

if(typeof document!=='undefined'&&document.querySelector('#app')){const app=new CampusApp();app.start();}

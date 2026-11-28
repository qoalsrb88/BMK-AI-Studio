import json,os,tempfile,unittest,zipfile
from pathlib import Path
from bmk_studio.core import Store,NOTE_IMPORT_MAX_BYTES
from bmk_studio.note_sync import (NoteFolderSync,NoteSyncError,BASE_KEY,MASS_MISSING,encode,note_path,path_category,safe_name,title_for,
                                  forget_file_base,backup_folder,plan_question,report_summary)

COMFY={'prompt':'1girl','negative':'lowres','loras':[{'name':'style','weight':.8,'enabled':True}],'notes':'memo'}

def node_write(path,doc):
    """What the ComfyUI node does on save: indent 1, LF, plus a .txt mirror."""
    path.parent.mkdir(parents=True,exist_ok=True)
    with open(path,'w',encoding='utf-8',newline='') as f:json.dump(doc,f,ensure_ascii=False,indent=1)
    path.with_suffix('.txt').write_text('[Prompt]\n'+doc.get('prompt',''),encoding='utf-8')
    return path

class NoteSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.folder=self.root/'bmk_notes';self.folder.mkdir()
        self.store=Store(self.root/'data');self.cache={}
        (self.folder/'.bmk_meta.json').write_text('{"categories":[]}',encoding='utf-8')
        (self.folder/'.bmk_param_presets.json').write_text('{"presets":[]}',encoding='utf-8')
    def tearDown(self):self.store.db.close();self.temp.cleanup()
    def engine(self):return NoteFolderSync(self.store,self.folder,self.cache)
    def sync(self):
        engine=self.engine();plan=engine.plan();return plan,engine.apply(plan)
    def body(self,nid):return json.loads(self.store.note(nid)[2])
    def file(self,rel):return json.loads((self.folder/rel).read_text(encoding='utf-8'))
    def entries(self):return {(r[3],r[1]):r for r in self.store.note_entries()}
    def assert_quiet(self):
        plan=self.engine().plan()
        self.assertEqual([a['op'] for a in plan['actions']],[]);self.assertEqual(plan['conflicts'],[])

    def connect(self):
        node_write(self.folder/'캐릭터'/'hero.json',COMFY);node_write(self.folder/'캐릭터'/'의상'/'coat.json',{**COMFY,'prompt':'coat'})
        node_write(self.folder/'.trash'/'20260101_000000_old.json',COMFY);(self.folder/'root.json').write_text(json.dumps(COMFY),encoding='utf-8')
        (self.folder/'캐릭터'/'workflow.json').write_text('{"nodes":[],"links":[]}',encoding='utf-8')
        same=self.store.save_note('hero',{'schema':1,'source':None,**COMFY},category='캐릭터')
        new=self.store.save_note('새 노트',{'schema':1,'prompt':'mine','negative':'','notes':'','source':'C:/img.png','future':{'kept':[1]}},category='MOSS')
        loose=self.store.save_note('loose',{'prompt':'p','negative':'','notes':''})
        clash=self.store.save_note('coat',{'prompt':'app coat','negative':'','notes':''},category='캐릭터/의상')
        archived=self.store.save_note('gone',{'prompt':'x','negative':'','notes':''},category='캐릭터');self.store.archive_note(archived)
        return same,new,loose,clash

    def test_first_connect_links_writes_and_reports_conflicts(self):
        same,new,loose,clash=self.connect()
        engine=self.engine();self.assertTrue(engine.fresh());plan=engine.plan()
        self.assertEqual(plan['counts'],{'link':1,'write':2});self.assertEqual([c['kind'] for c in plan['conflicts']],['occupied'])
        self.assertEqual(plan['conflicts'][0]['note_id'],clash);self.assertEqual(plan['ignored'],{'ComfyUI 워크플로':1})
        self.assertIn('MOSS (1)',plan_question(plan));self.assertIn('미분류 (1)',plan_question(plan))
        report=engine.apply(plan);self.assertEqual((report['written'],report['linked'],report['failed']),(2,1,[]))
        written=self.file('MOSS/새 노트.json');self.assertEqual(written,{'prompt':'mine','negative':'','notes':'','future':{'kept':[1]}})
        raw=(self.folder/'MOSS'/'새 노트.json').read_bytes();self.assertEqual(raw,encode(written));self.assertNotIn(b'\r\n',raw);self.assertFalse(raw.endswith(b'\n'))
        self.assertEqual(self.file('미분류/loose.json')['prompt'],'p');self.assertFalse((self.folder/'캐릭터'/'gone.json').exists())
        self.assertEqual(self.file('캐릭터/의상/coat.json')['prompt'],'coat')  # the clash is not overwritten
        self.assertEqual((self.folder/'.bmk_meta.json').read_text(encoding='utf-8'),'{"categories":[]}')
        self.assertEqual(len(self.store.note_entries()),4);self.assertFalse(self.engine().fresh())
        self.assertFalse(any(Path(p).name.startswith('.') and p.endswith('.tmp') for p in os.listdir(self.folder/'MOSS')))
        plan=self.engine().plan();self.assertEqual(plan['actions'],[]);self.assertEqual(len(plan['conflicts']),1)
        self.assertIn('충돌 1개',report_summary(report))

    def test_resolve_occupied_keep_app_and_keep_file(self):
        same,new,loose,clash=self.connect();self.sync()
        self.engine().resolve(clash,'캐릭터/의상/coat.json','app')
        self.assertEqual(self.file('캐릭터/의상/coat.json')['prompt'],'app coat')
        trash=sorted(p.name for p in (self.folder/'.trash').iterdir());self.assertTrue(any(n.endswith('_coat.json') for n in trash));self.assertTrue(any(n.endswith('_coat.txt') for n in trash))
        self.assert_quiet()
        # keep file: ComfyUI and the app both change; the app takes the file, its own text stays in history.
        node_write(self.folder/'캐릭터'/'hero.json',{**COMFY,'prompt':'comfy edit'})
        self.store.save_note('hero',{'schema':1,'source':None,**COMFY,'prompt':'app edit'},same,'캐릭터')
        plan,report=self.sync();self.assertEqual([c['kind'] for c in report['conflicts']],['both']);self.assertEqual(self.file('캐릭터/hero.json')['prompt'],'comfy edit')
        self.engine().resolve(same,'캐릭터/hero.json','file')
        body=self.body(same);self.assertEqual(body['prompt'],'comfy edit');self.assertEqual((body['schema'],body['source']),(1,None))
        self.assertIn('app edit',[json.loads(r[2])['prompt'] for r in self.store.revisions(same)])
        self.assert_quiet()

    def test_app_edits_rename_move_archive_and_restore(self):
        same,new,loose,clash=self.connect();self.sync();self.engine().resolve(clash,'캐릭터/의상/coat.json','file')
        self.store.save_note('hero',{'schema':1,'source':None,**COMFY,'prompt':'edited','extra':True},same,'캐릭터')
        plan,report=self.sync();self.assertEqual(report['written'],1)
        self.assertEqual(self.file('캐릭터/hero.json'),{**COMFY,'prompt':'edited','extra':True});self.assert_quiet()
        # ComfyUI rewrites its txt mirror itself; a moved note takes the mirror along and empty app folders go away.
        (self.folder/'MOSS'/'새 노트.txt').write_text('mirror',encoding='utf-8')
        self.store.save_note('renamed',self.body(new),new,'MOSS/sub');self.sync()
        self.assertTrue((self.folder/'MOSS'/'sub'/'renamed.json').exists());self.assertEqual((self.folder/'MOSS'/'sub'/'renamed.txt').read_text(encoding='utf-8'),'mirror')
        self.assertFalse((self.folder/'MOSS'/'새 노트.json').exists());self.assert_quiet()
        self.store.save_note('renamed',self.body(new),new,'다른곳');self.sync()
        self.assertTrue((self.folder/'다른곳'/'renamed.json').exists());self.assertFalse((self.folder/'MOSS').exists())  # app-created, now empty
        (self.folder/'캐릭터'/'keep.json').write_text(json.dumps(COMFY),encoding='utf-8');self.sync()
        self.store.save_note('hero',self.body(same),same,'영웅');self.sync()
        self.assertTrue((self.folder/'캐릭터').is_dir())  # a ComfyUI folder is never removed
        self.store.save_note('Hero',self.body(same),same,'영웅');self.sync()
        self.assertIn('Hero.json',os.listdir(self.folder/'영웅'))  # case-only rename
        self.store.archive_note(same);plan,report=self.sync();self.assertEqual(report['trashed'],1);self.assertFalse((self.folder/'영웅'/'Hero.json').exists())
        self.store.archive_note(same,False);self.sync();self.assertEqual(self.file('영웅/Hero.json')['prompt'],'edited');self.assert_quiet()

    def test_comfy_edits_renames_moves_and_deletes(self):
        same,new,loose,clash=self.connect();self.sync();self.engine().resolve(clash,'캐릭터/의상/coat.json','file')
        self.assertEqual(self.body(clash)['prompt'],'coat');self.assert_quiet()
        node_write(self.folder/'캐릭터'/'hero.json',{**COMFY,'prompt':'comfy','params':[{'value':1}]})
        plan,report=self.sync();self.assertEqual(report['updated'],[same])
        body=self.body(same);self.assertEqual((body['prompt'],body['params'],body['schema']),('comfy',[{'value':1}],1));self.assert_quiet()
        (self.folder/'캐릭터'/'renamed hero.json').parent.mkdir(exist_ok=True)
        os.rename(self.folder/'캐릭터'/'hero.json',self.folder/'캐릭터'/'renamed hero.json')
        plan,report=self.sync();self.assertEqual(report['imported'],[]);self.assertEqual(self.store.note(same)[1],'renamed hero')
        (self.folder/'새 분류').mkdir();os.rename(self.folder/'캐릭터'/'renamed hero.json',self.folder/'새 분류'/'renamed hero.json')
        self.sync();self.assertEqual(self.store.note(same)[3],'새 분류');self.assert_quiet()
        node_write(self.folder/'미분류'/'from comfy.json',{**COMFY,'prompt':'new'});node_write(self.folder/'깊은'/'곳'/'n.json',COMFY)
        plan,report=self.sync();self.assertEqual(len(report['imported']),2)
        self.assertEqual(self.entries()[('','from comfy')][1],'from comfy');self.assertIn(('깊은/곳','n'),self.entries())
        os.rename(self.folder/'새 분류'/'renamed hero.json',self.folder/'.trash'/'x_renamed hero.json')
        plan,report=self.sync();self.assertEqual(report['archived'],[same]);self.assertTrue(self.store.note(same)[4]);self.assert_quiet()

    def test_mass_missing_blocks_and_both_changed_writes_nothing(self):
        for i in range(MASS_MISSING):node_write(self.folder/'많은'/f'n{i}.json',{**COMFY,'prompt':f'p{i}'})
        self.sync();self.assertEqual(len(self.store.note_entries()),MASS_MISSING)
        for i in range(MASS_MISSING):(self.folder/'많은'/f'n{i}.json').unlink()
        plan=self.engine().plan();self.assertEqual(plan['blocked'],'missing');self.assertEqual(plan['archives'],MASS_MISSING)
        (self.folder/'gone').mkdir();self.assertRaises(NoteSyncError,NoteFolderSync(self.store,self.root/'nowhere').plan)

    def test_file_changed_after_planning_is_not_overwritten(self):
        nid=self.store.save_note('a',{'prompt':'app','negative':'','notes':''},category='c');self.sync()
        self.store.save_note('a',{'prompt':'app 2','negative':'','notes':''},nid,'c')
        engine=self.engine();plan=engine.plan();node_write(self.folder/'c'/'a.json',{**COMFY,'prompt':'comfy wins race'})
        report=engine.apply(plan);self.assertEqual((report['written'],report['skipped']),(0,1))
        self.assertEqual(self.file('c/a.json')['prompt'],'comfy wins race')
        plan=self.engine().plan();self.assertEqual([c['kind'] for c in plan['conflicts']],['both'])
        # The app note changed after planning: the file content is not taken over it.
        self.store.save_note('b',{'prompt':'b','negative':'','notes':''},category='c');self.sync()
        nid_b=self.entries()[('c','b')][0];node_write(self.folder/'c'/'b.json',{**COMFY,'prompt':'comfy b'})
        engine=self.engine();plan=engine.plan();self.store.save_note('b',{'prompt':'typed','negative':'','notes':''},nid_b,'c')
        report=engine.apply(plan);self.assertEqual(report['updated'],[]);self.assertEqual(self.body(nid_b)['prompt'],'typed')

    def test_duplicates_long_paths_and_editor_race(self):
        first=self.store.save_note('sa_me',{'prompt':'1','negative':'','notes':''},category='c')
        second=self.store.save_note('sa:me',{'prompt':'2','negative':'','notes':''},category='c')
        self.store.save_note('x'*250,{'prompt':'long','negative':'','notes':''},category='c')
        plan,report=self.sync();self.assertEqual(report['written'],1);self.assertEqual([c['kind'] for c in report['conflicts']],['duplicate'])
        self.assertTrue(any('240' in p['reason'] for p in report['problems']))
        self.assertEqual(self.file('c/sa_me.json')['prompt'],'2')  # the most recently saved note takes the name
        linked=self.store.db.execute('SELECT note_id FROM note_sync').fetchone()[0]
        node_write(self.folder/'c'/(Path(note_path(self.store.note(linked)[1],'c')).name),{**COMFY,'prompt':'comfy'})
        self.sync();forget_file_base(self.store,linked)
        self.assertEqual([a['op'] for a in self.engine().plan()['actions']],['link'])  # unchanged editor: nothing to ask
        forget_file_base(self.store,linked);self.store.save_note(self.store.note(linked)[1],{'prompt':'typed','negative':'','notes':''},linked,'c')
        self.assertEqual([c['kind'] for c in self.engine().plan()['conflicts'] if c['note_id']==linked],['both'])

    def test_names_backup_and_other_folder(self):
        self.assertEqual(safe_name(' .a:b?. '),'a_b_');self.assertEqual(note_path('',''),'미분류/제목 없는 노트.json')
        self.assertEqual(note_path('t','a/..b'),'a/b/t.json');self.assertEqual(path_category('미분류/x.json'),'');self.assertEqual(path_category('미분류/y/x.json'),'미분류/y')
        self.assertEqual(title_for('c/a_b.json','a:b'),'a:b');self.assertEqual(title_for('c/a_b.json','zz'),'a_b')
        node_write(self.folder/'c'/'n.json',COMFY);backup=backup_folder(self.folder,self.root/'backups')
        with zipfile.ZipFile(backup['path']) as archive:names=set(archive.namelist())
        self.assertEqual(names,{'.bmk_meta.json','.bmk_param_presets.json','c/n.json','c/n.txt'})
        self.sync();self.assertEqual(len(self.store.note_entries()),1)
        other=self.root/'other';other.mkdir();engine=NoteFolderSync(self.store,other)
        self.assertTrue(engine.fresh());plan=engine.plan();self.assertEqual(plan['counts'],{'write':1});engine.apply(plan)
        self.assertTrue((other/'c'/'n.json').exists());self.assertEqual(self.store.state(BASE_KEY)['folder'],os.path.normcase(os.path.abspath(other)))

    # Regressions found in the cross review.
    def linked(self,*specs):
        ids=[self.store.save_note(title,{'prompt':title,'negative':'','notes':''},category='c') for title in specs]
        self.sync();return ids
    def rows(self):return sorted(r[1].casefold() for r in self.store.db.execute('SELECT note_id,path FROM note_sync'))

    def test_a_deleted_file_name_is_not_taken_before_its_link_is_settled(self):
        a,b=self.linked('a','b')
        (self.folder/'c'/'b.json').unlink();self.store.save_note('b',self.body(a),a,'c')  # ComfyUI deletes b; the app renames a to b
        plan,report=self.sync();self.assertEqual(report['archived'],[b]);self.assertEqual(report['moved'],0)
        self.assertEqual(len(self.rows()),len(set(self.rows())))
        plan,report=self.sync();self.assertEqual(report['moved'],1);self.assertEqual(self.rows(),['c/b.json'])
        self.assertEqual(self.body(b)['prompt'],'b');self.assertEqual(self.file('c/b.json')['prompt'],'a');self.assert_quiet()

    def test_replace_retry_checks_the_file_again(self):
        nid,=self.linked('a');self.store.save_note('a',{'prompt':'app','negative':'','notes':''},nid,'c')
        import bmk_studio.note_sync as module
        real=module.os.replace;calls=[]
        def locked(src,dst):
            calls.append(dst)
            if len(calls)==1:
                node_write(Path(dst),{**COMFY,'prompt':'saved by comfy meanwhile'});raise PermissionError('in use')
            return real(src,dst)
        with unittest.mock.patch.object(module.os,'replace',locked):plan,report=self.sync()
        self.assertEqual((report['written'],report['skipped']),(0,1));self.assertEqual(len(calls),1)
        self.assertEqual(self.file('c/a.json')['prompt'],'saved by comfy meanwhile')

    def test_fields_the_node_drops_stay_in_the_app(self):
        nid=self.store.save_note('a',{'schema':1,'prompt':'p','negative':'','notes':'','loras':[{'name':'x'}],'future':{'kept':1}},category='c');self.sync()
        self.assertEqual(self.file('c/a.json')['future'],{'kept':1})
        node_write(self.folder/'c'/'a.json',{'prompt':'comfy','negative':'','loras':[],'notes':''})  # the node keeps its 6 keys only
        plan,report=self.sync();self.assertEqual(report['updated'],[nid])
        body=self.body(nid);self.assertEqual((body['prompt'],body['loras'],body['future'],body['schema']),('comfy',[],{'kept':1},1))
        self.assert_quiet()
        # First connect: an app note with extra fields links to the same file without a conflict.
        other=self.root/'other';node_write(other/'c'/'a.json',{'prompt':'comfy','negative':'','loras':[],'notes':''})
        plan=NoteFolderSync(self.store,other).plan();self.assertEqual(plan['counts'],{'link':1});self.assertEqual(plan['conflicts'],[])

    def test_other_json_is_never_replaced(self):
        nid,=self.linked('a');workflow=self.folder/'c'/'workflow.json';workflow.write_text('{"nodes":[],"links":[]}',encoding='utf-8')
        self.store.save_note('workflow',self.body(nid),nid,'c');plan,report=self.sync()
        self.assertEqual(report['conflicts'],[]);self.assertTrue(any('노트가 아닌' in p['reason'] for p in report['problems']))
        self.assertEqual(workflow.read_text(encoding='utf-8'),'{"nodes":[],"links":[]}');self.assertTrue((self.folder/'c'/'a.json').exists())
        self.assertRaises(NoteSyncError,self.engine().resolve,nid,'c/workflow.json','app')
        self.assertEqual(workflow.read_text(encoding='utf-8'),'{"nodes":[],"links":[]}')
        fresh=self.store.save_note('workflow',{'prompt':'new','negative':'','notes':''},category='c');plan,report=self.sync()
        self.assertTrue(any(p['title']=='workflow' for p in report['problems']));self.assertEqual(workflow.read_text(encoding='utf-8'),'{"nodes":[],"links":[]}')

    def test_swapped_names_are_reported_not_left_waiting(self):
        a,b=self.linked('a','b')
        self.store.save_note('b',self.body(a),a,'c');self.store.save_note('a',self.body(b),b,'c')
        plan,report=self.sync();self.assertEqual(sorted(c['kind'] for c in report['conflicts']),['swap','swap'])
        self.assertEqual((self.file('c/a.json')['prompt'],self.file('c/b.json')['prompt']),('a','b'))
        self.store.save_note('tmp',self.body(a),a,'c');self.sync();self.store.save_note('b',self.body(a),a,'c');self.sync();self.sync()
        self.assertEqual((self.file('c/a.json')['prompt'],self.file('c/b.json')['prompt']),('b','a'));self.assert_quiet()

    def test_case_only_rename_in_comfy_reaches_the_app(self):
        nid,=self.linked('hero');os.rename(self.folder/'c'/'hero.json',self.folder/'c'/'Hero.json')
        self.assertEqual(os.listdir(self.folder/'c'),['Hero.json'])
        if os.path.normcase('A')=='a':  # Windows: the old link still finds the file, only the spelling changed
            plan,report=self.sync();self.assertEqual(report['updated'],[nid]);self.assertEqual(self.store.note(nid)[1],'Hero')
            self.assertEqual(self.rows(),['c/hero.json']);self.assertEqual(self.store.db.execute('SELECT path FROM note_sync').fetchone()[0],'c/Hero.json')
            self.assert_quiet()

    def test_empty_folder_path_is_rejected(self):
        for blank in ('','   '):
            engine=NoteFolderSync(self.store,blank)
            self.assertTrue(engine.fresh())
            self.assertRaises(NoteSyncError,engine.plan)

    def test_existing_dot_tmp_file_is_preserved_on_write_and_race(self):
        nid,=self.linked('hero')
        stray=self.folder/'c'/'.hero.json.tmp'
        stray.write_bytes(b'external recovery bytes')
        self.store.save_note('hero',{'prompt':'updated','negative':'','notes':''},nid,'c')
        plan,report=self.sync()
        self.assertEqual(report['written'],1)
        self.assertEqual(stray.read_bytes(),b'external recovery bytes')
        # Also preserved when write_file loses a race (Changed).
        self.store.save_note('hero',{'prompt':'updated 2','negative':'','notes':''},nid,'c')
        engine=self.engine();plan=engine.plan()
        node_write(self.folder/'c'/'hero.json',{**COMFY,'prompt':'comfy race'})
        report=engine.apply(plan)
        self.assertEqual((report['written'],report['skipped']),(0,1))
        self.assertEqual(stray.read_bytes(),b'external recovery bytes')

    def test_non_note_json_at_previously_linked_path_is_never_trashed(self):
        nid,=self.linked('a')
        self.store.archive_note(nid,True)
        workflow=self.folder/'c'/'a.json'
        mirror=self.folder/'c'/'a.txt'
        workflow.write_text('{"nodes":[],"links":[]}',encoding='utf-8')
        mirror.write_text('keep mirror',encoding='utf-8')
        plan,report=self.sync()
        self.assertEqual(report['conflicts'],[])
        self.assertTrue(any('노트가 아닌' in p['reason'] for p in report['problems']))
        self.assertEqual(workflow.read_text(encoding='utf-8'),'{"nodes":[],"links":[]}')
        self.assertEqual(mirror.read_text(encoding='utf-8'),'keep mirror')
        self.assertRaises(NoteSyncError,self.engine().resolve,nid,'c/a.json','app')
        self.assertEqual(workflow.read_text(encoding='utf-8'),'{"nodes":[],"links":[]}')
        self.assertEqual(mirror.read_text(encoding='utf-8'),'keep mirror')

    def test_mass_missing_counts_edited_conflicts_toward_threshold(self):
        for i in range(MASS_MISSING):node_write(self.folder/'많은'/f'n{i}.json',{**COMFY,'prompt':f'p{i}'})
        self.sync()
        first=self.entries()[('많은','n0')][0]
        self.store.save_note('n0',{**COMFY,'prompt':'edited in app'},first,'많은')
        for i in range(MASS_MISSING):(self.folder/'많은'/f'n{i}.json').unlink()
        plan=self.engine().plan()
        self.assertEqual(plan['blocked'],'missing')
        self.assertEqual(plan['missing'],MASS_MISSING)
        self.assertEqual(plan['archives'],MASS_MISSING-1)
        self.assertEqual([c['kind'] for c in plan['conflicts']],['deleted'])

    def test_large_valid_bmk_note_syncs_roundtrip_and_large_non_note_is_ignored(self):
        big='x'*(NOTE_IMPORT_MAX_BYTES+4096)
        nid=self.store.save_note('big',{'aaa_extra':big,'prompt':'p','negative':'n','notes':'memo'},category='c')
        (self.folder/'c').mkdir(parents=True,exist_ok=True)
        (self.folder/'c'/'huge_non_note.json').write_text(json.dumps({'data':big}),encoding='utf-8')
        plan,report=self.sync()
        self.assertEqual((report['written'],report['problems'],report['failed']),(1,[],[]))
        self.assertIn('BMK 노트로 보기에 너무 큰 파일 (1MB 초과)',report['ignored'])
        # Next sync must remain quiet (not stuck in problems) and accept ComfyUI edits.
        self.assert_quiet()
        node_write(self.folder/'c'/'big.json',{'aaa_extra':big,'prompt':'comfy big','negative':'n','notes':'memo'})
        plan,report=self.sync()
        self.assertEqual(report['updated'],[nid])
        self.assertEqual(self.body(nid)['prompt'],'comfy big')
        self.assert_quiet()

    def test_unknown_field_with_class_type_syncs_normally(self):
        node_write(self.folder/'c'/'preset.json',{'prompt':'bird','negative':'','notes':'','future':{'class_type':'preset'}})
        plan,report=self.sync()
        self.assertEqual(len(report['imported']),1)
        self.assertEqual(report['ignored'],{})
        nid=report['imported'][0]
        self.assertEqual(self.body(nid)['future'],{'class_type':'preset'})
        self.assert_quiet()

    def test_bool_to_int_type_change_in_extra_field_updates_and_keeps_history(self):
        nid=self.store.save_note('typed',{'prompt':'p','negative':'','notes':'','future':{'value':True}},category='c')
        self.sync()
        before_revs=len(self.store.revisions(nid))
        node_write(self.folder/'c'/'typed.json',{'prompt':'p','negative':'','notes':'','future':{'value':1}})
        plan,report=self.sync()
        self.assertEqual(report['updated'],[nid])
        stored=self.body(nid)['future']['value']
        self.assertIs(type(stored),int)
        self.assertEqual(stored,1)
        self.assertEqual(len(self.store.revisions(nid)),before_revs+1)
        self.assert_quiet()

    def test_distinct_sharp_s_and_double_s_filenames_both_sync(self):
        node_write(self.folder/'c'/'Straße.json',{**COMFY,'prompt':'sharp s'})
        node_write(self.folder/'c'/'Strasse.json',{**COMFY,'prompt':'double s'})
        plan,report=self.sync()
        self.assertEqual(len(report['imported']),2)
        self.assertEqual(report['problems'],[])
        self.assertEqual(set(self.entries().keys()),{('c','Straße'),('c','Strasse')})
        self.assert_quiet()

    def test_path_key_collision_holds_linked_note_without_cross_contamination(self):
        import bmk_studio.note_sync as module
        nid=self.store.save_note('hero',{'prompt':'original','negative':'','notes':''},category='c')
        self.sync()
        node_write(self.folder/'c'/'a_intruder.json',{**COMFY,'prompt':'intruder'})
        # Simulate a case-sensitive folder where 'Hero.json' (sorting first) collides with linked 'hero.json'.
        real_key=module.path_key
        def colliding_key(rel):
            k=real_key(rel)
            return 'c/hero.json' if k in ('c/a_intruder.json','c/hero.json') else k
        with unittest.mock.patch.object(module,'path_key',colliding_key):
            plan,report=self.sync()
            self.assertEqual(report['updated'],[]);self.assertEqual(report['archived'],[]);self.assertEqual(report['imported'],[])
            self.assertEqual(self.body(nid)['prompt'],'original')
            self.assertTrue(any('경로 키가 겹치는 파일' in p['reason'] for p in report['problems']))
            # A new unlinked note targeting the colliding key must also be held back rather than written.
            self.store.save_note('a_intruder',{'prompt':'app new','negative':'','notes':''},category='c')
            plan2,report2=self.sync()
            self.assertEqual(report2['written'],0)
            self.assertEqual(self.file('c/a_intruder.json')['prompt'],'intruder')

    def test_resolve_keep_app_blocks_toctou_workflow_swap(self):
        nid,=self.linked('a')
        node_write(self.folder/'c'/'a.json',{**COMFY,'prompt':'comfy edit'})
        self.store.save_note('a',{'prompt':'app edit','negative':'','notes':''},nid,'c')
        self.sync()
        engine=self.engine();real_rep=engine.replaceable
        workflow=self.folder/'c'/'a.json';mirror=self.folder/'c'/'a.txt'
        mirror.write_text('keep mirror',encoding='utf-8')
        def swap_after_check(rel,own=None):
            h=real_rep(rel,own)
            workflow.write_text('{"nodes":[],"links":[]}',encoding='utf-8')
            return h
        with unittest.mock.patch.object(engine,'replaceable',swap_after_check):
            self.assertRaises(NoteSyncError,engine.resolve,nid,'c/a.json','app')
        self.assertEqual(workflow.read_text(encoding='utf-8'),'{"nodes":[],"links":[]}')
        self.assertEqual(mirror.read_text(encoding='utf-8'),'keep mirror')
        # Also verify archived note keep-app TOCTOU protection.
        node_write(workflow,{**COMFY,'prompt':'comfy edit 2'})
        self.store.archive_note(nid,True)
        with unittest.mock.patch.object(engine,'replaceable',swap_after_check):
            self.assertRaises(NoteSyncError,engine.resolve,nid,'c/a.json','app')
        self.assertEqual(workflow.read_text(encoding='utf-8'),'{"nodes":[],"links":[]}')

    def test_acknowledged_mass_missing_conflicts_do_not_repeat_block_until_new_missing(self):
        for i in range(MASS_MISSING+1):node_write(self.folder/'많은'/f'n{i}.json',{**COMFY,'prompt':f'p{i}'})
        self.sync()
        entries=self.entries()
        for i in range(MASS_MISSING):
            nid=entries[('많은',f'n{i}')][0]
            self.store.save_note(f'n{i}',{**COMFY,'prompt':f'edited {i}'},nid,'많은')
            (self.folder/'많은'/f'n{i}.json').unlink()
        first=self.engine().plan()
        self.assertEqual(first['blocked'],'missing');self.assertEqual(first['archives'],0);self.assertEqual(len(first['conflicts']),MASS_MISSING)
        second=self.engine().plan(acknowledged_missing=first['missing_items'])
        self.assertIsNone(second['blocked']);self.assertEqual(len(second['conflicts']),MASS_MISSING)
        # Reverting one deleted-conflict note back to last synced content turns it into archive -> must re-confirm.
        n0=entries[('많은','n0')][0]
        self.store.save_note('n0',{**COMFY,'prompt':'p0'},n0,'많은')
        reverted=self.engine().plan(acknowledged_missing=first['missing_items'])
        self.assertEqual(reverted['blocked'],'missing');self.assertEqual(reverted['archives'],1)
        # Restore edit and verify a 21st missing file also re-triggers the guard.
        self.store.save_note('n0',{**COMFY,'prompt':'edited 0'},n0,'많은')
        (self.folder/'많은'/f'n{MASS_MISSING}.json').unlink()
        third=self.engine().plan(acknowledged_missing=first['missing_items'])
        self.assertEqual(third['blocked'],'missing');self.assertEqual(third['missing'],MASS_MISSING+1)

    def test_moved_file_onto_colliding_key_holds_archive_and_too_long_resolve_preserves_old_file(self):
        import bmk_studio.note_sync as module
        # Moving a linked file onto a colliding path key must hold archiving rather than archiving the note.
        old_id,=self.linked('old')
        node_write(self.folder/'c'/'a_other.json',{**COMFY,'prompt':'other'})
        os.rename(self.folder/'c'/'old.json',self.folder/'c'/'moved.json')
        real_key=module.path_key
        def colliding(rel):
            k=real_key(rel)
            return 'c/moved.json' if k in ('c/a_other.json','c/moved.json') else k
        with unittest.mock.patch.object(module,'path_key',colliding):
            plan,report=self.sync()
            self.assertEqual(report['archived'],[])
            self.assertFalse(self.store.note(old_id)[4])
            self.assertTrue(any('보관을 보류함' in p['reason'] for p in report['problems']))
        # Resolving keep_app when the new target path exceeds 240 chars must fail before trashing the existing file.
        nid,=self.linked('short')
        node_write(self.folder/'c'/'short.json',{**COMFY,'prompt':'comfy edit'})
        self.store.save_note('x'*250,{'prompt':'app edit','negative':'','notes':''},nid,'c')
        self.assertRaises(NoteSyncError,self.engine().resolve,nid,'c/short.json','app')
        self.assertEqual(self.file('c/short.json')['prompt'],'comfy edit')
        self.assertTrue((self.folder/'c'/'short.txt').exists())
        # write_file with expected=None must refuse to overwrite a concurrently created file atomically.
        (self.folder/'c'/'race_new.json').write_text('{"nodes":[],"links":[]}',encoding='utf-8')
        from bmk_studio.note_sync import Changed
        self.assertRaises(Changed,self.engine().write_file,'c/race_new.json',b'{"prompt":"x","negative":"","notes":""}',None)
        self.assertEqual((self.folder/'c'/'race_new.json').read_text(encoding='utf-8'),'{"nodes":[],"links":[]}')

import unittest.mock
if __name__=='__main__':unittest.main()

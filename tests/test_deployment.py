"""Exercise release safety and GitHub Pages retries without network or credentials."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import deploy
import fixed


class Deployment(unittest.TestCase):
    def setUp(self):
        self.data={f:(fixed.ROOT/'pages'/f).read_bytes() for f in fixed.FILES}
        self.site=None
        self.tree=[]
        self.pages=None
        self.writes=[]
        self.api=patch.object(fixed,'api',self.fake)
        self.api.start()
        self.addCleanup(self.api.stop)

    def fake(self,path,method='GET',payload=None,missing=False):
        root='repos/Example/home'
        if method!='GET':
            self.writes.append((method,path))
        if path==root and missing:return self.site
        if path=='user/repos':
            self.assertEqual(payload,dict(name='home',description=fixed.LABEL,private=False,auto_init=True))
            self.site=dict(payload,full_name='Example/home',default_branch='main')
            return self.site
        if path==root+'/git/ref/heads/main':return {'object':{'sha':'tip'}}
        if path==root+'/git/commits/tip':return {'tree':{'sha':'base'}}
        if path==root+'/git/trees/base':return dict(sha='base',tree=self.tree)
        if path==root+'/git/trees':
            self.assertEqual(set(f['path'] for f in payload['tree']),set(fixed.FILES))
            for item in payload['tree']:
                b=item['content'].encode()
                self.assertEqual(self.data[item['path']],b)
                digest=hashlib.sha1(b'blob %d\0'%len(b)+b,usedforsecurity=False).hexdigest()
                self.tree.append(dict(path=item['path'],sha=digest,type='blob'))
            return dict(sha='newtree')
        if path==root+'/git/commits':
            self.assertEqual(payload['parents'],['tip'])
            return dict(sha='newtip')
        if path==root+'/git/refs/heads/main':
            self.assertEqual(payload,{'sha':'newtip','force':False})
            return {}
        if path==root+'/pages':
            if method=='POST':self.pages=payload
            return self.pages
        self.fail(path)

    def publish(self):
        return fixed.publish('Example','home',self.data)

    def test_retry(self):
        self.assertEqual(self.publish(),'https://example.github.io/home/')
        self.assertEqual(self.pages,{'source':{'branch':'main','path':'/'}})
        self.assertEqual(len(self.writes),5)
        self.writes.clear()
        self.publish()
        self.assertEqual(self.writes,[])

    def test_conflicts(self):
        self.publish()
        self.writes.clear()
        for changes in (dict(private=True),dict(description='other'),dict(fork=True),
                        dict(full_name='Other/home')):
            with patch.dict(self.site,changes),self.assertRaises(RuntimeError):self.publish()
        with patch.dict(self.pages,cname='example.com'),self.assertRaises(RuntimeError):self.publish()
        self.tree.append(dict(type='blob',path='mydata',sha='x'))
        with self.assertRaises(RuntimeError):self.publish()
        self.assertEqual(self.writes,[])

    def test_bad_package(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            archive=folder/'bad.zip'
            archive.write_bytes(b'not a release')
            with self.assertRaisesRegex(RuntimeError,'校验失败'):deploy.unpack(archive,folder)
            self.assertFalse((folder/deploy.NAME).exists())


if __name__=='__main__':unittest.main()
